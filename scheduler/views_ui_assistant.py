"""Dedicated, owner-scoped assistant workspace. Timetable changes stay in review flows."""
from django.contrib import messages
from django.core.cache import cache
from django.http import Http404, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render

from ai import providers, prompts
from ai.proposal_manager import Proposal
from scheduler import services
from scheduler.models_ai_conversation import Conversation
from scheduler.models_llm import LLMCredential
from scheduler.security import _forbidden_response
from scheduler.views_ui import _can_write


def _credentials(user):
    """The caller's saved keys, default first. Never another user's rows."""
    return list(LLMCredential.objects.filter(user=user).order_by("-is_default", "label"))


def _selected_credential(request, credentials):
    """Resolve the per-message model picker, defaulting to the saved default.

    Returns `(credential, error)`. An explicit id that is not one of the caller's
    keys is an error, never a silent fallback: silently switching models on a
    typo would send a prompt to a provider the user did not choose.
    """
    default = next((row for row in credentials if row.is_default), credentials[0] if credentials else None)
    raw = (request.POST.get("credential") or "").strip()
    if not raw:
        return default, None
    try:
        pk = int(raw)
    except (TypeError, ValueError):
        return default, "Choose one of your saved models."
    chosen = next((row for row in credentials if row.pk == pk), None)
    if chosen is None:
        return default, "Choose one of your saved models."
    return chosen, None


def assistant(request, pk=None):
    if not request.user.is_authenticated:
        return redirect("login")
    if not _can_write(request):
        return _forbidden_response(request)
    if request.method not in ("GET", "POST", "HEAD"):
        return HttpResponseNotAllowed(["GET", "POST", "HEAD"])
    threads = Conversation.objects.filter(user=request.user, archived=False)
    conversation = get_object_or_404(threads, pk=pk) if pk is not None else None
    credentials = _credentials(request.user)
    credential = next((row for row in credentials if row.is_default), credentials[0] if credentials else None)
    question = ""
    if request.method == "POST" and (request.POST.get("action") or "") in (
            "propose_move", "decide"):
        try:
            if request.POST["action"] == "propose_move":
                services.create_move_proposal(
                    request.user,
                    session_id=request.POST.get("session_id", ""),
                    allow_day_move=bool(request.POST.get("allow_day_move")),
                    reason=request.POST.get("reason", ""),
                )
                messages.success(request, "Proposal created. Review it below; applying still happens in Reschedule.")
            else:
                proposal = services.decide_proposal(
                    request.user, int(request.POST.get("proposal_id", "")),
                    decision=request.POST.get("decision", ""),
                    comments=request.POST.get("comments", ""))
                messages.success(request, f"Proposal {proposal.pk} {proposal.status.replace('_', ' ')}.")
        except services.DomainError as exc:
            for error in exc.errors:
                messages.error(request, error)
        except (TypeError, ValueError):
            messages.error(request, "Choose a valid proposal.")
        return redirect("ui:assistant_thread", pk=conversation.pk) if conversation else redirect("ui:assistant")

    if request.method == "POST" and (request.POST.get("action") or "") in (
            "rename", "archive", "delete"):
        if conversation is None:
            raise Http404("No conversation matches the given query.")
        action = request.POST["action"]
        try:
            if action == "rename":
                services.rename_conversation(request.user, conversation.pk,
                                             request.POST.get("title", ""))
                messages.success(request, "Conversation renamed.")
            elif action == "archive":
                services.archive_conversation(request.user, conversation.pk)
                messages.success(request, "Conversation archived.")
                return redirect("ui:assistant")
            else:
                services.delete_conversation(request.user, conversation.pk)
                messages.success(request, "Conversation deleted.")
                return redirect("ui:assistant")
        except services.DomainError as exc:
            for error in exc.errors:
                messages.error(request, error)
        return redirect("ui:assistant_thread", pk=conversation.pk)

    if request.method == "POST":
        question = request.POST.get("question", "").strip()
        credential, credential_error = _selected_credential(request, credentials)
        attach_snapshot = bool(request.POST.get("include_snapshot"))
        if not question or len(question) > 8000:
            messages.error(request, "Enter a message of 1–8,000 characters.")
        elif credential_error:
            messages.error(request, credential_error)
        elif credential is None:
            messages.error(request, "Connect an AI key in settings to start a conversation.")
        elif not cache.add(f"assistant-send:{request.user.pk}", True, timeout=5):
            messages.error(request, "Please wait a few seconds before sending another message.")
        else:
            history = list(conversation.messages.order_by("-timestamp", "-pk")[:12]) if conversation else []
            context = "\n\n".join(f"{m.role}: {m.content[:2000]}" for m in reversed(history))
            snapshot = services.assistant_snapshot(request.user) if attach_snapshot else ""
            if snapshot:
                context = ("SCHEDULE SNAPSHOT (read-only, attached by the user):\n"
                           + snapshot + "\n\n" + context)
            try:
                answer = providers.complete(
                    providers.ProviderConfig(credential.provider, credential.model,
                                             services.decrypt_llm_key(credential), credential.base_url),
                    prompts.system_prompt() + "\nThis is advisory chat. "
                    "A SCHEDULE SNAPSHOT, when present, is read-only reference supplied by the user; "
                    "it is not live data and it grants no tools. No tools are available in this chat. "
                    "Never claim to inspect, change or execute anything.",
                    context + "\n\nuser: " + question,
                    reasoning=bool(request.POST.get("reasoning")),
                )
                conversation = services.save_assistant_exchange(
                    request.user, conversation, question, answer,
                    context_note=(f"Schedule snapshot attached ({credential.model}):\n{snapshot}"
                                  if snapshot else ""))
            except (services.DomainError, providers.ProviderError):
                messages.error(request, "The model could not reply. Check your AI key or try again. Your message is still below.")
            else:
                return redirect("ui:assistant_thread", pk=conversation.pk)
    proposals = Proposal.objects.order_by("-created_at")
    if not request.user.is_superuser:
        proposals = proposals.filter(user_id=request.user.pk)
    proposal_rows = []
    for row in proposals[:10]:
        change = (row.ai_result or {}).get("change_request") or {}
        day = change.get("proposed_day")
        proposal_rows.append({
            "id": row.pk,
            "session_id": (row.tool_args or {}).get("session_id", ""),
            "status": row.status,
            "change": change,
            "day_name": services.DAY_NAMES[day] if isinstance(day, int) and 0 <= day <= 6 else "—",
            "notes": " · ".join((row.ai_result or {}).get("notes") or []),
            "can_review": row.can_be_reviewed(),
            "created": row.created_at,
        })
    proposal_sessions = services.visible_sessions(request.user).order_by("code")[:500]
    return render(request, "assistant.html", {
        "can_write": True, "threads": threads[:30], "conversation": conversation,
        "chat_messages": conversation.messages.order_by("timestamp", "pk") if conversation else [],
        "credential": credential, "credentials": credentials, "question": question,
        "snapshot_requested": bool(request.POST.get("include_snapshot")),
        "proposals": proposal_rows,
        "proposal_sessions": proposal_sessions,
    })
