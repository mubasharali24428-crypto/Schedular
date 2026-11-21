"""One policy for every model-backed chat path.

Before this module the assistant workspace, the BYOK console and the legacy
`/ai/ai/` action each had their own input limit, cooldown, credential lookup and
error wording. This is the single place those decisions live: question limits,
per-user cooldown, daily call budget, concurrency lock, prompt assembly, bounded
history, credential ownership and the advisory-only contract.

The provider call itself stays in `ai.providers`; this module never writes the
timetable. A successful exchange is persisted only through
`scheduler.services.save_assistant_exchange`.
"""
from __future__ import annotations

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from ai import providers, prompts
from scheduler import services
from scheduler.models_llm import LLMCredential

MAX_QUESTION_CHARS = 8000
COOLDOWN_SECONDS = 5
BUSY_SECONDS = 180
DAILY_CALLS_DEFAULT = 200
ADVISORY_RULES = (
    "This is advisory chat. A DATA DIGEST, when present, is a read-only catalogue "
    "of this database; answer inventory questions (rooms, teachers, courses) from "
    "it and never invent rows. A SCHEDULE SNAPSHOT, when present, is read-only "
    "reference supplied by the user. An ENGINE RESULT, when present, was computed "
    "by the scheduler engine for this turn: quote its numbers, describe it as a "
    "read-only dry run when it says saved=false, and never recompute or invent a "
    "number. No tools are callable in this workspace even though a tool list may "
    "appear above; ignore that list. No write path exists here: never claim to "
    "have saved, applied or published anything. If the user asks about rooms, "
    "teachers, courses or slots, the DATA DIGEST is your access to this workspace: "
    "never reply that you lack access; answer from the digest and any ENGINE RESULT, "
    "and name the specific field if it is genuinely absent."
)


class ChatError(Exception):
    """A user-facing chat refusal (bad input, no key, cooldown, budget)."""


def _cache_get(key, default=None):
    try:
        return cache.get(key, default)
    except Exception:  # noqa: BLE001 — availability beats a stamp
        return default


def _cache_add(key, value, timeout) -> bool:
    try:
        return bool(cache.add(key, value, timeout))
    except Exception:  # noqa: BLE001 — a cache outage must not block chat
        return True


def _cache_delete(key) -> None:
    try:
        cache.delete(key)
    except Exception:  # noqa: BLE001
        pass


def validate_question(question) -> str:
    text = (question or "").strip()
    if not text:
        raise ChatError("Enter a message of 1–8,000 characters.")
    if len(text) > MAX_QUESTION_CHARS:
        raise ChatError("Enter a message of 1–8,000 characters.")
    return text


def resolve_credential(user, requested_pk=None):
    """One of the caller's keys, default-first. A foreign id is a refusal."""
    credentials = LLMCredential.objects.filter(user=user).order_by("-is_default", "label")
    if requested_pk not in (None, ""):
        try:
            pk = int(requested_pk)
        except (TypeError, ValueError):
            raise ChatError("Choose one of your saved models.") from None
        chosen = credentials.filter(pk=pk).first()
        if chosen is None:
            raise ChatError("Choose one of your saved models.")
        return chosen
    chosen = credentials.filter(is_default=True).first() or credentials.first()
    if chosen is None:
        raise ChatError("Connect an AI key in settings to start a conversation.")
    return chosen


def claim_send(user) -> None:
    """Cooldown then daily call budget, shared by every entry point."""
    if not _cache_add(f"assistant-send:{getattr(user, 'pk', 'anon')}", True, COOLDOWN_SECONDS):
        raise ChatError("Please wait a few seconds before sending another message.")

    limit = int(getattr(settings, "SCHED_LLM_DAILY_CALLS", DAILY_CALLS_DEFAULT) or 0)
    if limit <= 0:
        return
    day = timezone.localdate().isoformat()
    key = f"llm-calls:{getattr(user, 'pk', 'anon')}:{day}"
    try:
        cache.add(key, 0, 86400)
        try:
            used = cache.incr(key)
        except ValueError:
            cache.set(key, 1, 86400)
            used = 1
    except Exception:  # noqa: BLE001 — budget is best-effort, availability wins
        return
    if used > limit:
        raise ChatError(
            f"Daily assistant limit reached ({limit} calls). Try again tomorrow."
        )


def acquire_busy(user) -> None:
    if not _cache_add(f"chat-busy:{getattr(user, 'pk', 'anon')}", True, BUSY_SECONDS):
        raise ChatError("A reply is already in progress.")


def release_busy(user) -> None:
    _cache_delete(f"chat-busy:{getattr(user, 'pk', 'anon')}")


def system_prompt() -> str:
    return prompts.system_prompt() + "\n" + ADVISORY_RULES


def history_text(conversation, limit: int = 12) -> str:
    if conversation is None:
        return ""
    history = list(conversation.messages.order_by("-timestamp", "-pk")[:limit])
    return "\n\n".join(f"{message.role}: {message.content[:2000]}"
                       for message in reversed(history))


def build_prompt(conversation, question: str, snapshot: str = "",
                 engine_context: str = "", data_digest: str = "") -> tuple[str, str]:
    """(system, user turn) shared by one-shot and streamed calls."""
    context = history_text(conversation)
    if data_digest:
        context = data_digest + "\n\n" + context
    if snapshot:
        context = ("SCHEDULE SNAPSHOT (read-only, attached by the user):\n"
                   + snapshot + "\n\n" + context)
    if engine_context:
        context = engine_context + "\n\n" + context
    return system_prompt(), context + "\n\nuser: " + question


def context_note(credential, snapshot: str) -> str:
    return (f"Schedule snapshot attached ({credential.model}):\n{snapshot}"
            if snapshot else "")


def _provider_config(credential):
    try:
        key = services.decrypt_llm_key(credential)
    except services.DomainError as exc:
        raise ChatError(exc.errors[0] if exc.errors else "The AI key could not be read.") from None
    return providers.ProviderConfig(credential.provider, credential.model,
                                    key, credential.base_url)


def ask(user, question: str, credential, *, reasoning: bool = False,
        conversation=None, snapshot: str = "", complete_fn=None, persist: bool = True,
        engine=None, data_digest: str = ""):
    """One-shot answer; persists only after a successful provider reply.

    ``persist=False`` keeps the same limits, prompt and provider policy but
    skips the transcript write — used by the key console's try-it box and the
    deprecated JSON chat action, which are not conversation threads.

    ``engine`` is an `engine_bridge.answer()` result: its facts go into the
    prompt and, when persisted, its chart becomes a tool message on the thread.
    """
    question = validate_question(question)
    engine_context = ""
    if engine:
        from scheduler import engine_bridge
        engine_context = engine_bridge.context(engine)
    system, user_turn = build_prompt(conversation, question, snapshot, engine_context,
                                     data_digest)
    complete_fn = complete_fn or providers.complete
    try:
        answer = complete_fn(
            _provider_config(credential),
            system, user_turn, reasoning=bool(reasoning),
        )
    except providers.ProviderError as exc:
        raise ChatError("The model could not reply. Check your AI key or try again.") from exc
    if not persist:
        return conversation, answer
    return services.save_assistant_exchange(
        user, conversation, question, answer,
        context_note=context_note(credential, snapshot), engine=engine,
    ), answer


def stream(user, question: str, credential, *, reasoning: bool = False,
           conversation=None, snapshot: str = "", cancel=None, stream_fn=None,
           engine=None, data_digest: str = ""):
    """Yield text deltas. Persistence is the caller's job after the loop."""
    question = validate_question(question)
    engine_context = ""
    if engine:
        from scheduler import engine_bridge
        engine_context = engine_bridge.context(engine)
    system, user_turn = build_prompt(conversation, question, snapshot, engine_context,
                                     data_digest)
    stream_fn = stream_fn or providers.stream_complete
    config = _provider_config(credential)
    for chunk in stream_fn(
        config, system, user_turn, reasoning=bool(reasoning), cancel=cancel,
    ):
        yield chunk


def save_streamed(user, conversation, question: str, answer: str, credential, snapshot: str,
                  engine=None):
    return services.save_assistant_exchange(
        user, conversation, validate_question(question), answer,
        context_note=context_note(credential, snapshot), engine=engine,
    )
