"""Dedicated, owner-scoped assistant workspace. Timetable changes stay in review flows."""
import json

from django.contrib import messages
from django.core.cache import cache
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, HttpResponseNotAllowed, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone

from ai import providers, visuals
from ai.proposal_manager import Proposal
from scheduler import chat_service, engine_bridge, services, transcript
from scheduler.models_ai_conversation import Conversation
from scheduler.models_llm import LLMCredential
from scheduler.security import _forbidden_response
from scheduler.views_ui import _can_write


def _credentials(user):
    """The caller's saved keys, default first. Never another user's rows."""
    return list(LLMCredential.objects.filter(user=user).order_by("-is_default", "label"))


def _conversation_for(user, raw_pk):
    if raw_pk in (None, ""):
        return None
    try:
        pk = int(raw_pk)
    except (TypeError, ValueError):
        raise Http404("No conversation matches the given query.") from None
    return get_object_or_404(
        Conversation.objects.filter(user=user, archived=False), pk=pk)


def _sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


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
            "restore", "delete_archived"):
        try:
            if request.POST["action"] == "restore":
                services.restore_conversation(
                    request.user, request.POST.get("conversation"))
                messages.success(request, "Conversation restored.")
            else:
                services.delete_archived_conversation(
                    request.user, request.POST.get("conversation"))
                messages.success(request, "Archived conversation deleted.")
        except services.DomainError as exc:
            for error in exc.errors:
                messages.error(request, error)
        except (TypeError, ValueError):
            messages.error(request, "Choose a valid archived conversation.")
        return redirect("ui:assistant")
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
        question = request.POST.get("question", "")
        try:
            credential = chat_service.resolve_credential(
                request.user, request.POST.get("credential"))
            chat_service.claim_send(request.user)
            chat_service.acquire_busy(request.user)
            try:
                snapshot = (services.assistant_snapshot(request.user)
                            if request.POST.get("include_snapshot") else "")
                engine = engine_bridge.answer(request.user, question)
                conversation, _answer = chat_service.ask(
                    request.user, question, credential,
                    reasoning=bool(request.POST.get("reasoning")),
                    conversation=conversation,
                    snapshot=snapshot,
                    complete_fn=providers.complete,
                    engine=engine,
                    data_digest=engine_bridge.data_digest(request.user),
                )
            finally:
                chat_service.release_busy(request.user)
        except chat_service.ChatError as exc:
            messages.error(request, str(exc))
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

    query = (request.GET.get("q") or "").strip()
    show_archived = request.GET.get("archived") == "1"
    listing = Conversation.objects.filter(user=request.user, archived=show_archived)
    if query:
        listing = listing.filter(title__icontains=query)
    thread_page = Paginator(listing.order_by("-updated_at", "-pk"), 20).get_page(
        request.GET.get("page"))
    counts = Conversation.objects.filter(user=request.user).aggregate(
        active=Count("id", filter=Q(archived=False)),
        archived=Count("id", filter=Q(archived=True)),
    )

    # In-chat visual: if the last user turn asked for a chart, attach the
    # engine-derived visual to this reply. The numbers come from the solver
    # output (_visual_spec), never from the model.
    turn_visual = None
    chat_rows = []
    if conversation:
        history = list(conversation.messages.order_by("timestamp", "pk"))
        last_user = next((m for m in reversed(history) if m.role == "user"), None)
        # Engine artefacts now persist as tool rows, so the tail attachment is
        # only for older threads that predate it (and for pinned charts it
        # would otherwise draw a second copy).
        has_artefact = any(m.role == "tool" and m.tool_name in ("visual", "engine")
                           for m in history)
        kind = visuals.detect_visual_intent(last_user.content if last_user else "")
        if kind and not has_artefact:
            spec = _visual_spec(request, kind, query=last_user.content if last_user else "")
            if spec is not None:
                svg = visuals.spec_to_svg(spec) if spec["kind"] in ("bar", "stat") else ""
                turn_visual = {"kind": kind, "spec": spec, "svg": svg,
                               "query": last_user.content if last_user else ""}
        for message in history:
            row = {"role": message.role, "content": message.content, "visual": None}
            if message.role == "tool" and message.tool_name in ("visual", "engine"):
                try:
                    payload = json.loads(message.content)
                except (ValueError, TypeError):
                    payload = None
                spec = payload.get("spec") if isinstance(payload, dict) else None
                if isinstance(spec, dict) and spec.get("kind"):
                    svg = (visuals.spec_to_svg(spec)
                           if spec["kind"] in ("bar", "stat") else "")
                    row["visual"] = {"spec": spec, "svg": svg}
                elif message.tool_name == "visual":
                    row["visual"] = None
            chat_rows.append(row)

    return render(request, "assistant.html", {
        "can_write": True,
        "turn_visual": turn_visual,
        "chat_rows": chat_rows,
        "visual_kinds": visuals.VISUAL_TOPICS_KINDS,
        "threads": thread_page.object_list,
        "thread_page": thread_page,
        "thread_query": query,
        "show_archived": show_archived,
        "active_count": counts["active"],
        "archived_count": counts["archived"],
        "conversation": conversation,
        "chat_messages": conversation.messages.order_by("timestamp", "pk") if conversation else [],
        "credential": credential, "credentials": credentials, "question": question,
        "snapshot_requested": bool(request.POST.get("include_snapshot")),
        "proposals": proposal_rows,
        "proposal_sessions": proposal_sessions,
    })


def assistant_export(request, pk):
    """Download a conversation as a Markdown transcript. Owner-scoped."""
    if not request.user.is_authenticated:
        return redirect("login")
    if not _can_write(request):
        return _forbidden_response(request)
    conversation = get_object_or_404(
        Conversation.objects.filter(user=request.user), pk=pk)
    body = transcript.to_markdown(
        conversation.title,
        conversation.messages.order_by("timestamp", "pk").values_list("role", "content"))
    response = HttpResponse(body, content_type="text/markdown; charset=utf-8")
    response["Content-Disposition"] = (
        f'attachment; filename="conversation-{conversation.pk}.md"')
    return response


def assistant_stream(request):
    """POST -> SSE stream of model deltas. One shared policy with `assistant`."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "Sign in to use the assistant."}, status=401)
    if not _can_write(request):
        return _forbidden_response(request)
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])

    try:
        conversation = _conversation_for(request.user, request.POST.get("conversation"))
        question = chat_service.validate_question(request.POST.get("question", ""))
        credential = chat_service.resolve_credential(
            request.user, request.POST.get("credential"))
        chat_service.claim_send(request.user)
        chat_service.acquire_busy(request.user)
    except Http404:
        return JsonResponse({"error": "Conversation not found."}, status=404)
    except chat_service.ChatError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    snapshot = (services.assistant_snapshot(request.user)
                if request.POST.get("include_snapshot") else "")
    reasoning = bool(request.POST.get("reasoning"))
    cancel_key = f"assistant-cancel:{request.user.pk}"
    cache.set(cancel_key, False, 300)
    cancelled = lambda: bool(cache.get(cancel_key))  # noqa: E731 — tiny local predicate

    def events():
        parts: list[str] = []
        engine = None
        try:
            # Engine first: the model must answer from real numbers, not from
            # its own guess about the week. A dry run writes nothing.
            engine = engine_bridge.answer(request.user, question)
            for chunk in chat_service.stream(
                request.user, question, credential,
                reasoning=reasoning, conversation=conversation, snapshot=snapshot,
                cancel=cancelled, stream_fn=providers.stream_complete,
                engine=engine,
                data_digest=engine_bridge.data_digest(request.user),
            ):
                parts.append(chunk)
                yield _sse("token", {"text": chunk})
            if cancelled():
                yield _sse("cancelled", {})
                return
            answer = "".join(parts)
            if not answer.strip():
                yield _sse("error", {"message": "The model returned an empty reply."})
                return
            saved = chat_service.save_streamed(
                request.user, conversation, question, answer, credential, snapshot,
                engine=engine)
            # Live chart: the engine's own spec, pushed before "done" so it
            # appears mid-stream. Falls back to the topic detector for older
            # conversations where the bridge found nothing.
            spec = (engine or {}).get("spec")
            if spec is None:
                kind = visuals.detect_visual_intent(question)
                spec = _visual_spec(request, kind, query=question) if kind else None
            if spec is not None:
                svg = visuals.spec_to_svg(spec) if spec["kind"] in ("bar", "stat") else ""
                yield _sse("visual", {
                    "kind": spec["kind"],
                    "html": render_to_string("partials/chart.html",
                                             {"spec": spec, "svg": svg})})
            yield _sse("done", {
                "url": reverse("ui:assistant_thread", args=[saved.pk]),
                "conversation": saved.pk,
            })
        except chat_service.ChatError as exc:
            yield _sse("error", {"message": str(exc)})
        except providers.ProviderError:
            yield _sse("error", {"message": "The model could not reply. Check your AI key or try again."})
        except services.DomainError as exc:
            yield _sse("error", {"message": "; ".join(exc.errors)})
        finally:
            cache.delete(cancel_key)
            chat_service.release_busy(request.user)

    response = StreamingHttpResponse(events(), content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


def assistant_cancel(request):
    """Cooperative stop for the caller's in-flight stream."""
    if not request.user.is_authenticated:
        return JsonResponse({"cancelled": False, "error": "Sign in."}, status=401)
    if not _can_write(request):
        return _forbidden_response(request)
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    cache.set(f"assistant-cancel:{request.user.pk}", True, 300)
    return JsonResponse({"cancelled": True})


# --- Assistant visuals: the agent renders the ENGINE's result, never a schedule
# of its own. Every spec here is derived from solver output (utilisation, the
# week grid, the utilisation report) so "math is in the engine" holds. Read-only
# and opt-in: reached from the Visualise control or an in-chat chart request.

VISUAL_KINDS = ("utilisation", "capacity", "grid", "clashes")


def _visual_spec(request, kind, query=""):
    """Request-shaped adapter over `engine_bridge.visual_spec` (one implementation
    behind the toolbar, the downloads and the in-chat chart)."""
    return engine_bridge.visual_spec(request.user, kind, query=query)


def _day_index(raw, default: int) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if 0 <= value <= 6 else default


def assistant_availability_print(request):
    """Print-ready room availability for a day range (default Mon-Fri).

    Same engine read as the chat answer (`engine_bridge.range_schedule`), so the
    sheet a chat link opens cannot disagree with the numbers in the chat.
    """
    if not request.user.is_authenticated:
        return redirect("login")
    if not _can_write(request):
        return _forbidden_response(request)
    start = _day_index(request.GET.get("from"), 0)
    end = _day_index(request.GET.get("to"), 4)
    if start > end:
        start, end = end, start
    day_names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    return render(request, "availability_print.html", {
        "schedule": engine_bridge.range_schedule(request.user, start, end),
        "start": start, "end": end, "generated": timezone.now(),
        "range_label": f"{day_names[start]}–{day_names[end]}",
    })


def assistant_visual(request, kind):
    if not request.user.is_authenticated:
        return redirect("login")
    if not _can_write(request):
        return _forbidden_response(request)
    if kind not in VISUAL_KINDS:
        raise Http404("Unknown visual.")
    spec = _visual_spec(request, kind, query=request.GET.get("q", ""))
    if request.GET.get("partial"):
        if spec is None:
            return HttpResponse("")
        svg = visuals.spec_to_svg(spec) if spec["kind"] in ("bar", "stat") else ""
        pin_conversation = None
        raw = request.GET.get("conversation")
        if raw:
            pin_conversation = Conversation.objects.filter(
                user=request.user, pk=raw if str(raw).isdigit() else -1).first()
        return render(request, "partials/chart.html", {
            "spec": spec, "svg": svg, "pin_conversation": pin_conversation,
            "pin_kind": kind, "pin_query": request.GET.get("q", "")})
    if spec is None:
        return render(request, "assistant_visual.html",
                      {"kind": kind, "spec": None, "svg": "",
                       "empty": "Nothing published yet to visualise."})
    fmt = request.GET.get("format")
    if fmt == "csv":
        response = HttpResponse(visuals.spec_to_csv(spec), content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="{kind}.csv"'
        return response
    if fmt == "svg" and spec["kind"] != "grid":
        response = HttpResponse(visuals.spec_to_svg(spec),
                                content_type="image/svg+xml")
        response["Content-Disposition"] = f'attachment; filename="{kind}.svg"'
        return response
    svg = visuals.spec_to_svg(spec) if spec["kind"] in ("bar", "stat") else ""
    return render(request, "assistant_visual.html",
                  {"kind": kind, "spec": spec, "svg": svg, "empty": ""})


def assistant_pin(request):
    """POST: persist the current engine-derived chart onto the conversation so it
    stays in the history. Engine data only; ownership checked in the service."""
    if not request.user.is_authenticated:
        return redirect("login")
    if not _can_write(request):
        return _forbidden_response(request)
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    conversation = _conversation_for(request.user, request.POST.get("conversation"))
    if conversation is None:
        raise Http404("No conversation to pin to.")
    kind = request.POST.get("kind", "")
    if kind not in VISUAL_KINDS:
        raise Http404("Unknown visual.")
    spec = _visual_spec(request, kind, query=request.POST.get("q", ""))
    if spec is not None:
        try:
            services.pin_visual(request.user, conversation, spec)
            messages.success(request, "Chart pinned to this conversation.")
        except services.DomainError as exc:
            for error in exc.errors:
                messages.error(request, error)
    return redirect("ui:assistant_thread", pk=conversation.pk)
