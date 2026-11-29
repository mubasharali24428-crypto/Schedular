"""A3 UI views — the layer that was missing.

A3 delivered ten templates and `config/urls.py` still held `urlpatterns = []`, so
nothing rendered: no view called `render()`, no URL name the templates reference
existed. This module (and `views_ui_urls.py`) is that missing layer, written by A0
as an unblock and owned by A3 from here.

Three rules are kept deliberately:
* `export.build()` is A5's function — the UI calls it and shapes nothing itself;
* a window's `applies_to` is forced to carry a MOCK:/OFFICIAL: label, so the window
  editor can never write an unlabelled timing (AGENTS.md "MOCK tag or fail");
* **this module holds no ORM mutation.** Every write lives in `scheduler/services.py`
  (fix #67), so a plugin/MCP surface can run one without going through HTTP. A view
  is parse -> call -> render/redirect, and nothing else. Reading, rendering,
  messages, redirects and the role/visibility gates that decide a RESPONSE stay
  here; the department scope, the hide-don't-confirm predicate, the `dept` stamp
  and the bounded session-code retry moved to the service layer, because those are
  domain rules and not request handling.
"""

from __future__ import annotations

import csv
import io
import os
import secrets
from urllib.parse import urlencode
import uuid

from django import forms
import json

from django.conf import settings as dj_settings
from django.contrib import messages
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import Http404, HttpResponse, HttpResponseBadRequest, HttpResponseNotAllowed, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from export.build import to_csv as export_to_csv  # A5's; UI never implements export
from export.formats import build_ics as export_to_ics  # A5's; UI never implements export
from export.formats import build_pdf_html as export_to_pdf  # A5's; UI never implements export
from export.occurrences import build_ics as occurrence_ics, to_csv as occurrence_csv  # A5's dated-term feeds
from scheduler import services
from scheduler.assignments_api import solver_request_from_db
from scheduler.ics_tokens import room_from, teacher_from  # P51 teacher + 4.6 room ICS subscriptions
from scheduler.models import ChangeRequest, Room, Session
from scheduler.models_notify import NOTIFY_EVENTS, Notification, NotificationPreference
from scheduler.models_power import TeacherAvailability, TeacherSkill
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.models_windows import RoomWindow
from scheduler.notify import notify_publish, notify_repair_applied, notify_request_waiting
from scheduler.reschedule_api import RescheduleError, preview, published_version  # S11-R4 repair flow
# `_forbidden_response` is imported, not re-created: a role refusal raised in this
# module then carries byte-identical body + HX-Redirect shape to the middleware's,
# so there is one 403 in the project instead of two that can drift (fix #34). The
# setup wizard's token refusal goes through it for the same reason.
from scheduler.security import (  # the role vocabulary (FaceScope audit pattern)
    WRITE_ROLES,
    _forbidden_response,
    require_write_role,
    role_of,
)
# `audit` is re-exported, not reimplemented: the write and the AuditLog row it
# produces belong together, and importing rather than wrapping keeps
# `views_ui.audit` resolving for every existing caller.
from scheduler.services import DAY_NAMES, FLAG_REASONS, audit
from solver.types import ContractError  # plan-gate errors surface as admin messages, not 500s

# DAY_NAMES is the day vocabulary and now lives beside the code that validates
# against it (services.day_name / services.parse_days); re-exported here because
# the week-grid partials and the flag form are built from it.
SLOTS_PER_DAY = 20  # 08:00-18:00 in 30-minute steps

# State changes only ever via POST/DELETE (FaceScope parity: a GET must never
# mutate — it bypasses CSRF and prefetchers can trigger it).
SAFE_ONLY = ("GET", "HEAD", "OPTIONS")
MUTATING = ("POST", "DELETE", "PUT", "PATCH")


def _can_write(request) -> bool:
    # Display-layer only (defense in depth, not the security boundary):
    # SecurityMiddleware already 403s teacher POSTs; this just hides the buttons.
    return role_of(getattr(request, "user", None)) in WRITE_ROLES


# --- P42 residual: department scope for the read paths ------------------------
# can_view_request closed the change-request queue. The same audit found three
# more read paths that cross department boundaries and that a *change-request*
# predicate cannot gate, because the objects there carry a department code and
# nothing personal: the sessions list (Session.dept), the teachers list (every
# AppUser row -- name, erp_id, per-teacher request count) and the publish page
# (other departments' drafts, plus the placements of whichever version happens
# to be published most recently).
#
# The gate is AppUser.can_view_department. services.department_scope is how a
# caller asks "which single department may this read?", and it delegates the
# department itself to AppUser.department_of -- the same resolution
# can_view_request uses -- so a view and a predicate cannot answer that question
# differently. None means "unrestricted" and is produced by role_of(user) ==
# "admin" ONLY; "" means the caller's department could not be resolved, which
# every list below reads as "nothing", i.e. fail closed. It moved to the service
# layer (fix #67) because it is the rule, not the rendering; this alias keeps the
# name every existing caller and test already uses.


def _department_scope(user) -> str | None:
    """The one department this caller may read, or None for unrestricted."""
    return services.department_scope(user)


# --- P46: notification wiring (site toggles) + Phase 2 per-user matrix -------
# The NOTIFY_ON_* settings are the GLOBAL master switches above the per-user
# matrix (services.NOTIFY_EVENT_MASTER maps event types to them), read at call
# time, default True. No-SMTP-env (blank or Django's "localhost" default)
# disables the email channel only — the in-app inbox works without SMTP.
NOTIFY_TOGGLES = (
    ("NOTIFY_ON_PUBLISH", "Publish notifications"),
    ("NOTIFY_ON_REQUEST", "Request notifications"),
    ("NOTIFY_ON_REPAIR", "Repair notifications"),
    ("NOTIFY_ON_DIGEST", "Weekly digest notifications"),
)


def _notify_on(toggle: str) -> bool:
    return bool(getattr(dj_settings, toggle, True))


def _smtp_configured() -> bool:
    return (getattr(dj_settings, "EMAIL_HOST", "") or "") not in ("", "localhost")


def _maybe_notify(request, toggle: str, send) -> None:
    """Fail-safe at the call site: send failure is audited, primary action
    continues. Blank recipient = silent skip (nothing to send to)."""
    if not _notify_on(toggle) or not _smtp_configured():
        return
    event_type = {"NOTIFY_ON_PUBLISH": "publish", "NOTIFY_ON_REPAIR": "repair"}.get(toggle)
    if event_type and not services.notify_wants(request.user, event_type, "email"):
        return
    to = (getattr(getattr(request, "user", None), "email", "") or "").strip()
    if not to:
        return
    try:
        send(to)
    except Exception as exc:
        audit("notify_failed", toggle, to, str(exc)[:200])



def _section_published_counts(semester: str | None = None) -> dict:
    """Published-block count per section code (P50: draft rows never counted)."""
    try:
        version = published_version(semester)
    except RescheduleError:
        return {}
    sessions = {s.code: (s.section_ids or []) for s in Session.objects.all()}
    counts: dict = {}
    for a in version.assignments.all():
        for code in sessions.get(a.session_id, []):
            counts[code] = counts.get(code, 0) + 1
    return counts


def sections_context(semester: str | None = None) -> list:
    counts: dict = {}
    for payload in Session.objects.values_list("section_ids", flat=True):
        for code in payload or []:
            counts[code] = counts.get(code, 0) + 1
    published = _section_published_counts(semester)
    rows = []
    for section in Section.objects.all():
        rows.append({"id": section.pk, "name": section.code, "semester": section.semester,
                      "department": section.department, "section_count": counts.get(section.code, 0),
                      "published_blocks": published.get(section.code, 0)})
    # Section codes that only exist inside sessions are shown too, marked as unmapped.
    # P75: one query for all known codes — the old per-code .exists() was an N+1.
    known = set(Section.objects.values_list("code", flat=True))
    for code, count in sorted(counts.items()):
        if code not in known:
            rows.append({"id": None, "name": code, "semester": "—", "department": "—", "section_count": count})
    return rows


# Rooms shown in the dashboard "Room use" panel before it truncates to a
# "showing top N of M" footer. Chosen to cover a small faculty in full while
# keeping a large one to the rooms that actually carry load.
ROOM_USE_LIMIT = 15


def dashboard(request):
    from scheduler.models_llm import LLMCredential
    from solver.util import summary as util_summary
    from solver.util import utilization
    label, saved = _export_saved_assignments(request)
    scope = _department_scope(getattr(request, "user", None))
    version = (_published_version(department=scope) if scope != "" else None)
    rooms = list(Room.objects.prefetch_related("window_rows").all())
    sessions = list(_visible_sessions(request))
    sections = Section.objects.all()
    if scope is not None:
        sections = sections.filter(department=scope) if scope else sections.none()
    heatmap, util_note = [], ""
    if saved:
        try:
            room_payloads = [
                {"id": r.code,
                 "windows": [w.to_contract() for w in r.window_rows.all()]}
                for r in rooms
            ]
            util = utilization(saved, room_payloads)
            heatmap = sorted(
                ({"room": room_id, "pct": round(v["pct"], 1)} for room_id, v in util.items()),
                key=lambda row: -row["pct"])
            summary = util_summary(util)
            util_note = (f"{summary['rooms_used']} of {len(util)} rooms in use · "
                         f"mean {summary['mean_pct']:.0f}%")
        except Exception:
            heatmap, util_note = [], ""
    # The heatmap lists every room; cap the panel to the top rooms by
    # utilisation so a large faculty does not dump a wall of 0.0% rows onto the
    # first screen. heatmap_total keeps the full count for an honest footer.
    heatmap_total = len(heatmap)
    if heatmap_total > ROOM_USE_LIMIT:
        heatmap = heatmap[:ROOM_USE_LIMIT]
    grid = None
    if saved:
        grid = build_weekgrid(
            saved,
            {s.code: s.course for s in sessions},
            {r.code: r.type for r in rooms},
            room_names={r.code: r.name for r in rooms})

    # "Today" is computed once from the SAME scoped snapshot the panels above
    # use: a department can never see another department's placements here even
    # when the published row is institution-wide (`_export_saved_assignments`
    # already filters those rows to visible sessions).
    weekday = timezone.localdate().weekday()
    now_hm = timezone.localtime().strftime("%H:%M")
    today_rows = []
    if saved:
        by_code = {s.code: s for s in sessions}
        for row in sorted((r for r in saved if r["day"] == weekday), key=lambda r: r["start"]):
            session = by_code.get(row["session_id"])
            if session is None:
                continue
            today_rows.append({
                "start": row["start"], "end": row["end"], "room_id": row["room_id"],
                "session_id": row["session_id"],
                "course": session.course,
                "sections": ", ".join(session.section_ids or []),
                "substitute": row.get("substitute_teacher") or "",
                "is_next": False,
            })
        next_marked = False
        for row in today_rows:
            if not next_marked and row["start"] >= now_hm:
                row["is_next"] = True
                next_marked = True

    pending = sum(row.status == "pending" for row in _visible_requests(request))
    can_write = _can_write(request)
    is_admin = role_of(getattr(request, "user", None)) == "admin"
    publication = None
    if version is not None:
        publication = {
            "label": f"{version.semester}/{version.department}",
            "updated": timezone.localtime(version.updated_at),
            "engine": version.engine,
        }

    attention = []
    if scope == "" and not is_admin:
        attention.append({
            "tone": "warn", "title": "No department assigned",
            "detail": "Scoped reads and the request queue stay empty until an administrator assigns one.",
            "url": reverse("ui:settings"),
        })
    if version is None:
        attention.append({
            "tone": "info", "title": "Nothing published yet",
            "detail": "Publish a draft to fill this week, the exports and teacher views.",
            "url": reverse("ui:publish_page") if can_write else reverse("ui:my_timetable"),
        })
    if pending:
        attention.append({
            "tone": "warn", "title": f"{pending} request{'s' if pending != 1 else ''} waiting",
            "detail": "Approve, reject or open the thread before publishing again.",
            "url": reverse("ui:requests"),
        })
    if version is not None:
        drafts = TimetableVersion.objects.filter(state="draft")
        if scope is not None:
            drafts = drafts.filter(department=scope) if scope else drafts.none()
        if drafts.filter(updated_at__gt=version.updated_at).exists():
            attention.append({
                "tone": "info", "title": "A draft is newer than the published week",
                "detail": "Publish the draft when the edits are reviewed.",
                "url": reverse("ui:publish_page"),
            })
    mock_windows = RoomWindow.objects.filter(is_official=False).count()
    if mock_windows:
        attention.append({
            "tone": "info", "title": "Lab timings are still MOCK",
            "detail": f"{mock_windows} window{'s' if mock_windows != 1 else ''} carry a MOCK label; verify before a real publish.",
            "url": reverse("ui:windows"),
        })
    if can_write and not LLMCredential.objects.filter(user=request.user).exists():
        attention.append({
            "tone": "info", "title": "AI assistant not connected",
            "detail": "Add a provider key to chat about clashes and drafts.",
            "url": reverse("ui:llm_keys"),
        })

    return render(request, "dashboard.html", {
        "can_write": can_write,
        "kpi": {
            "sections": sections.count(),
            "rooms": len(rooms),
            "sessions": len(sessions),
            "windows": RoomWindow.objects.count(),
            "requests": pending,
        },
        "sessions": sessions[:5],
        "label": label or "draft",
        "grid": grid,
        "heatmap": heatmap,
        "heatmap_total": heatmap_total,
        "heatmap_limit": ROOM_USE_LIMIT,
        "util_note": util_note,
        "waste": (services.capacity_waste_report(
            version, session_codes={s.code for s in sessions}) if version else {}),
        "today_rows": today_rows,
        "today_label": f"{DAY_NAMES[weekday]} {timezone.localdate():%d %b}",
        "publication": publication,
        "attention": attention[:4],
        "is_admin": is_admin,
    })


# --- fix #19: race-safe Session.code (logic now in services) ------------------
# The generator, its bounded retry and the exhaustion error live in
# `scheduler/services.py` (`next_session_code` / `insert_session` /
# `SessionCodeExhausted`): a plugin that can create a session has to get the same
# race safety the form does, and the old code was a count-then-insert against a
# unique column that could also hand out a code that was already taken after a
# delete. The three names below are adapters, kept because the fix-#19 tests drive
# them from THIS module — and because `_create_session` resolves
# `_next_session_code` in this module's namespace at call time, which is how those
# tests make the generator collide on purpose.
SessionCodeExhausted = services.SessionCodeExhausted
SESSION_CODE_ATTEMPTS = services.SESSION_CODE_ATTEMPTS


def _next_session_code() -> str:
    """services.next_session_code, under the name this module has always used."""
    return services.next_session_code()


def _create_session(**fields) -> Session:
    """services.insert_session, handing it THIS module's generator as the factory."""
    return services.insert_session(code_factory=_next_session_code, **fields)


# The `dept` stamp is `services.session_department` (Wave 0 fix #1): a session is
# visible only to its own department, so the stamp comes from the caller's own
# resolved scope — the exact value the listing filters on — and a non-admin never
# chooses it. Both adapters below kept their signatures for existing callers.


def _known_department_codes() -> set:
    """Every department code the data actually contains."""
    return services.known_department_codes()


def _session_department(request, errors: list) -> str | None:
    """services.session_department for the caller on `request`, appending its errors."""
    dept, found = services.session_department(getattr(request, "user", None),
                                              request.POST.get("dept"))
    errors.extend(found)
    return dept


@require_write_role(refusal="html")  # the add form below writes; readers only GET
def sessions(request):
    if request.method == "POST":
        # Parse only: form text into typed values. A value that is not a number at
        # all is the form's error to word, so it never reaches the service.
        errors = []
        try:
            duration = int(request.POST.get("duration_min") or 0)
        except (TypeError, ValueError):
            duration = None
            errors.append("duration_min must be a number")
        try:
            strength = int(request.POST.get("combined_strength") or 0)
            if strength < 0:
                errors.append("combined_strength must be zero or more")
        except (TypeError, ValueError):
            strength = 0
            errors.append("combined_strength must be a number")
        if errors:
            for error in errors:
                messages.error(request, f"Session not created — {error}")
        else:
            try:
                session = services.create_session(
                    course=request.POST.get("course", "").strip(),
                    duration_min=duration,
                    is_merged=request.POST.get("is_merged") == "true",
                    section_ids=[part.strip() for part in
                                 request.POST.get("section_ids", "").split(",") if part.strip()],
                    combined_strength=strength,
                    required_room_type=request.POST.get("required_room_type") or None,
                    windows_group=request.POST.get("windows_group") or None,
                    required_features=[part for part in (request.POST.get("required_features") or "").split(",") if part.strip()],
                    # The stamp is the service's decision (department_scope, or the
                    # posted code for an admin), and an unknown code is refused there
                    # before anything is inserted.
                    dept=request.POST.get("dept"),
                    user=getattr(request, "user", None),
                    code_factory=_next_session_code,
                )
            except services.DomainError as exc:
                for error in exc.errors:
                    messages.error(request, f"Session not created — {error}")
            except SessionCodeExhausted as exc:
                messages.error(request, f"Session not created — {exc}, try again.")
            else:
                if request.POST.get("room_id"):
                    messages.info(request, "Room assignment is produced by the solver and is not stored on the session.")
                messages.success(
                    request,
                    f"Session {session.code} created (merge {'ON' if session.is_merged else 'OFF'}; "
                    f"department {session.dept or 'unmapped - visible to admins only'}).")
        rows = _visible_sessions(request).order_by("code")
        return render(request, "partials/sessions_rows.html",
                      {"can_write": _can_write(request), **paginate(rows, request, key="sessions")})
    rows = _visible_sessions(request).order_by("code")
    return render(request, "sessions.html",
                  {"can_write": _can_write(request), **paginate(rows, request, key="sessions")})


def session_options(request):
    """Datalist options for the session pickers, fetched on focus.

    The term editor and the exam form each used to embed the entire catalogue as
    a `<select>`; this is the same list as a searchable `<input list>` payload,
    scoped exactly like every other session read.
    """
    sessions = _visible_sessions(request).order_by("code").only("code", "course")
    return render(request, "partials/session_options.html", {"sessions": sessions})


def sessions_partial(request):
    """Table fragment for an innerHTML swap — paged like every other list.

    It used to return the whole visible catalogue (147 KB at 448 sessions) on
    the grounds that the dashboard had no pager target; the dashboard truncates
    to five rows and links to /sessions/ instead, so this is now an ordinary
    list surface.
    """
    rows = _visible_sessions(request).order_by("code")
    return render(request, "partials/sessions_table.html", {
        "can_write": _can_write(request),
        **paginate(rows, request, key="sessions"),
    })


def paginate(rows, request, per_page: int = 50, window: int = 5, key: str = "rows"):
    """One page of `rows` for the list grids, with prev/next links.

    /sessions/ alone renders 448 rows today (306 of them from the realistic
    seed) and /publish/ will render a full snapshot once the same data is
    published, so an uncapped `for` loop is no longer a small-page problem.
    The window is a link list (not a slice) so a caller with 20 pages still
    sees first/last, and `query` keeps whatever filter the caller was using.
    """
    from django.core.paginator import Paginator
    pages = Paginator(rows, per_page)
    page = pages.get_page(request.GET.get("page"))
    try:
        current = int(page.number)
    except (TypeError, ValueError):
        current = 1
    links = [number for number in range(1, pages.num_pages + 1)
             if number in (1, pages.num_pages) or abs(number - current) <= window]
    return {key: page.object_list,
            "pager": {"page": page, "links": links, "query": _page_query(request),
                      "url": request.path}}


def _page_query(request) -> str:
    """The caller's query string with `page` removed, for building pager links."""
    parts = [f"{key}={value}" for key, value in request.GET.items() if key != "page"]
    return "&".join(parts)


def _visible_sessions(request):
    """Sessions in the caller's department — services.visible_sessions, request-shaped."""
    return services.visible_sessions(getattr(request, "user", None))


@require_write_role(refusal="html")  # a teacher must not delete a session row
def session_delete(request, pk: int):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    try:
        services.delete_session(pk, user=getattr(request, "user", None))
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    messages.success(request, "Session deleted.")
    # P42 follow-up: the write's 200 response re-renders the grid, so it
    # must carry exactly the rows the caller may read -- the same
    # _department_scope(user) filter the `sessions` / `sessions_partial`
    # views use. Session.objects.all() here handed every department's
    # sessions back through the delete's own response (a read leak
    # delivered by a mutation's 200).
    rows = _visible_sessions(request).order_by("code")
    return render(request, "partials/sessions_rows.html",
                  {"can_write": _can_write(request), **paginate(rows, request, key="sessions")})


def _room_rows():
    """Rooms with their window count annotated.

    `partials/rooms_table.html` renders `r.window_rows.count` per row; a bare
    queryset makes that one COUNT query per room (91 today), and the page plus
    its `hx-get` load fragment do it twice. The annotation is the whole fix.
    """
    from django.db.models import Count
    return Room.objects.annotate(n_windows=Count("window_rows"))


def _window_rows():
    return RoomWindow.objects.select_related("room").order_by("room__code", "start")


@require_write_role(refusal="html")  # add-a-room posts here
def rooms(request):
    if request.method == "POST":
        code = request.POST.get("code", "").strip() or request.POST.get("name", "").strip()
        errors = []
        try:
            capacity = int(request.POST.get("capacity") or 0)
        except (TypeError, ValueError):
            capacity = 0
            errors.append("capacity must be a number")
        if errors:
            for error in errors:
                messages.error(request, error)
        else:
            try:
                room, created = services.create_room(
                    code=code,
                    capacity=capacity,
                    room_type=request.POST.get("type") or "theory",
                    home_dept=request.POST.get("home_dept", "").strip(),
                    features=[part for part in (request.POST.get("features") or "").split(",") if part.strip()],
                )
            except services.DomainError as exc:
                for error in exc.errors:
                    messages.error(request, error)
            else:
                messages.success(request, f"Room {room.code} {'created' if created else 'already exists'}.")
        return render(request, "partials/rooms_rows.html", {"rooms": _room_rows(), "can_write": _can_write(request)})
    return render(request, "rooms.html", {"rooms": _room_rows(), "can_write": _can_write(request)})


def rooms_partial(request):
    # M-1: a room feed URL is a 365-day bearer credential for that room's whole
    # timetable (signed, not revocable). It exists so an operator can paste it
    # into a wall display, so only a caller who may write gets to see it —
    # every other reader sees the room row without the token.
    can_write = _can_write(request)
    rooms = list(_room_rows())
    if can_write:
        from scheduler.ics_tokens import room_token_for

        for room in rooms:
            room.ics_token = room_token_for(room.code)
            room.ics_url = f"/room/ics/{room.ics_token}/"
    return render(request, "partials/rooms_table.html", {
        "rooms": rooms, "can_write": can_write})


@require_write_role(refusal="html")  # a teacher must not delete a room
def room_delete(request, pk: int):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    try:
        services.delete_room(pk, user=getattr(request, "user", None))
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    return render(request, "partials/rooms_rows.html", {"rooms": _room_rows(), "can_write": _can_write(request)})


@require_write_role(refusal="html")  # M-1 showed this link to writers only; this is its other half
def room_ics_revoke(request, pk: int):
    """Take one room's displayed ICS link down. POST-only.

    The link in `/rooms/` is a 365-day bearer credential for that room's timetable.
    M-1 (2026-10-26) restricted who could *see* it; nothing could revoke a copy that
    had already escaped onto a wall display, and the only lever was rotating
    `DJANGO_SECRET_KEY`. This cuts that one link; the room's next mint still works,
    because the cutoff is keyed on the token, not the room (see `models_feed`).
    """
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST"])
    room = Room.objects.filter(pk=pk).first()
    if room is None:
        raise Http404("no such room")
    try:
        row = services.revoke_feed_link(
            request.user, request.POST.get("token", ""), room=room,
            reason=request.POST.get("reason", ""))
        messages.success(request,
                         f"Feed link for room {row.subject} is cut off. Reload the display to get a new one.")
    except services.NotFound:
        raise Http404("no such room") from None
    except services.DomainError as exc:
        for error in exc.errors:
            messages.error(request, f"Feed link not revoked — {error}")
    # Table-only rows partial, like the other room writes: the control swaps
    # #rooms-grid's innerHTML, and the flash rides in as OOB.
    return render(request, "partials/rooms_rows.html",
                  {"rooms": _room_rows(), "can_write": _can_write(request)})


@require_write_role(refusal="html")  # add-a-section posts here
def sections(request):
    if request.method == "POST":
        try:
            section, created = services.create_section(
                code=request.POST.get("name", "").strip(),
                semester=request.POST.get("semester", "").strip(),
                department=request.POST.get("department", "").strip(),
            )
        except services.DomainError as exc:
            for error in exc.errors:
                messages.error(request, f"Section not created — {error}")
        else:
            messages.success(request, f"Section {section.code} {'created' if created else 'already exists'}.")
        return render(request, "partials/sections_rows.html", {"sections": sections_context(), "can_write": _can_write(request)})
    return render(request, "sections.html", {"sections": sections_context(request.GET.get("semester") or None), "can_write": _can_write(request)})


@require_write_role(refusal="html")  # a teacher must not delete a section
def section_delete(request, pk: int):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    try:
        services.delete_section(pk, user=getattr(request, "user", None))
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    return render(request, "partials/sections_rows.html", {"sections": sections_context(), "can_write": _can_write(request)})


def section_timeline(request, code: str):
    """GET-only: one section's week from the published snapshot only (P50).

    Matches Assignment rows whose Session DB row's section_ids contain the code;
    unknown codes 404, missing/empty snapshots render a card (never a 500)."""
    section = get_object_or_404(Section, code=code)
    try:
        version = published_version(request.GET.get("semester") or None)
    except RescheduleError:
        version = None
    rows = []
    grid_rows = []
    if version is not None:
        sessions = {s.code: s for s in Session.objects.all()}
        for a in version.assignments.all().order_by("day", "start"):
            session = sessions.get(a.session_id)
            if session is not None and code in (session.section_ids or []) and 0 <= a.day <= 4:
                rows.append({"day": DAY_NAMES[a.day], "start": a.start,
                             "end": a.end, "room": a.room_id, "course": session.course})
                grid_rows.append({"session_id": a.session_id, "day": a.day, "start": a.start,
                                  "end": a.end, "room_id": a.room_id,
                                  "substitute_teacher": a.substitute_teacher})
    grid = None
    if grid_rows:
        rooms = list(Room.objects.all())
        room_types = {r.code: r.type for r in rooms}
        grid = build_weekgrid(grid_rows,
                              {code_: s.course for code_, s in sessions.items()},
                              room_types, room_names={r.code: r.name for r in rooms})
    grouped = [(name, [r for r in rows if r["day"] == name])
               for name in (DAY_NAMES[d] for d in range(5))]
    return render(request, "section_timeline.html", {"can_write": _can_write(request),
                "section": section, "version": version, "grid": grid,
                "grouped": [(name, day_rows) for name, day_rows in grouped if day_rows],
                "total": len(rows)})


def _minutes(hhmm: str):
    """'HH:MM' -> minutes past midnight, or None. Alias of services.minutes."""
    return services.minutes(hhmm)


def open_slots() -> int:
    """Half-hour slots a week genuinely has room for, counted from the window data."""
    total = 0
    # prefetch: 91 rooms x one window query on every dashboard load is the whole
    # cost of this function; two queries do the same work.
    for room in Room.objects.prefetch_related("window_rows"):
        windows = list(room.window_rows.all())
        if not windows:
            total += 5 * SLOTS_PER_DAY  # no window rows = open Mon-Fri, stated, not assumed
            continue
        for window in windows:
            start, end = _minutes(window.start), _minutes(window.end)
            if start is None or end is None:
                continue
            total += max(0, (end - start) // 30) * len(window.days or [])
    return total


def teacher_rows(user=None) -> list:
    """Teacher rows `user` may read, each carrying its own request count.

    This list is another department's faculty roll: name, erp_id and how many
    change requests that person has filed. Queryset filter rather than Python
    iteration because AppUser.department is a plain column, with the same
    list-vs-predicate equivalence test as the sessions list.

    `user=None` resolves to no department and therefore to no rows. That is
    deliberate and fail-closed: a caller that forgets to pass the request's user
    gets an empty list, never every department's faculty.
    """
    scope = _department_scope(user)
    queryset = AppUser.objects.filter(role="teacher")
    if scope is not None:
        queryset = queryset.filter(department=scope) if scope else queryset.none()
    counts: dict = {}
    for name in ChangeRequest.objects.values_list("teacher", flat=True):
        counts[name] = counts.get(name, 0) + 1
    return [
        {"id": row.pk, "name": row.name, "role": row.role, "erp_id": row.erp_id,
         "requests": counts.get(row.name, 0)}
        for row in queryset
    ]


def teachers(request):
    rows = teacher_rows(getattr(request, "user", None))
    return render(request, "teachers.html", {
        "can_write": _can_write(request),
        "teachers": rows,
        "kpi": {
            # Scoped with the table, not globally: an institution-wide teacher
            # count sitting above a department-filtered roster still discloses
            # the size of every other faculty, and it contradicted the table
            # directly underneath it.
            "teachers": len(rows),
            "with_requests": sum(1 for row in rows if row["requests"]),
            "open_slots": open_slots(),
        },
    })


def teachers_partial(request):
    return render(request, "partials/teachers_table.html",
                  {"teachers": teacher_rows(getattr(request, "user", None))})


@require_write_role(refusal="html")  # add-a-window posts here
def windows(request):
    if request.method == "POST":
        try:
            window = services.create_room_window(
                room_code=request.POST.get("room_id", "").strip(),
                days=services.parse_days(request.POST.get("days", "")),
                start=request.POST.get("start", ""),
                end=request.POST.get("end", ""),
                applies_to=request.POST.get("applies_to", ""),
            )
        except services.DomainError as exc:
            for error in exc.errors:
                messages.error(request, f"Window not added — {error}")
        else:
            messages.success(request, f"Window added for {window.room.code} labelled {window.applies_to}.")
        return render(request, "partials/windows_rows.html", {"windows": _window_rows(), "rooms": _room_rows(), "can_write": _can_write(request)})
    rows = _window_rows()
    # The badge used to be a hardcoded "MOCK — EDITABLE", which became a lie the
    # first time an OFFICIAL window was recorded; counts come from the rows now.
    official = sum(1 for row in rows if row.is_official)
    return render(request, "windows.html", {"windows": rows, "rooms": _room_rows(),
                                            "official_count": official,
                                            "mock_count": len(rows) - official,
                                            "can_write": _can_write(request)})


@require_write_role(refusal="html")  # a teacher must not delete a room window
def window_delete(request, pk: int):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    try:
        services.delete_room_window(pk, user=getattr(request, "user", None))
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    messages.success(request, "Window deleted.")
    return render(request, "partials/windows_rows.html", {"windows": _window_rows(), "rooms": _room_rows(), "can_write": _can_write(request)})


# --- fix #17: department-scoped change-request gate --------------------------
# `AppUser.can_view_request` (models_version.py:78) was written carefully, is
# fail-closed, and has 13 test references in test_dept_authz.py — and had ZERO
# production callers: the queue listed every department's requests and the decide
# endpoint took any pk. Both call sites below go through the predicate, so the
# list and the single-object decision share one authority and cannot drift from
# those tests. docs/next_100_sessions.md:103 called this DONE; it was not.


def _visible_requests(request) -> list:
    """services.visible_requests, request-shaped: what this caller may see."""
    return services.visible_requests(getattr(request, "user", None))


def _hidden_change_request(request, pk):
    """One outcome for both "no such row" and "not yours": 404.

    403 was the alternative and it is wrong here — it confirms the row exists,
    and existence across a department boundary is itself the leak ("does MECH
    have an open queue?"). Both cases return the same response, so the response
    cannot be used to probe another department's queue; HTMX callers are sent
    back to their own (already filtered) queue instead of dying on a dead swap.
    This is the same HTMX header convention security.py uses for 401/403.
    """
    if request.headers.get("HX-Request") == "true":
        response = HttpResponse(status=404)
        response["HX-Redirect"] = reverse("ui:requests")
        return response
    raise Http404("No ChangeRequest matches the given query.")


def _visible_change_request(request, pk):
    """services.visible_change_request, request-shaped: the row, or None."""
    return services.visible_change_request(getattr(request, "user", None), pk)


def requests_page(request):
    from scheduler.models import ChangeRequest
    user = getattr(request, "user", None)
    names = services.teacher_names(user) if user and user.is_authenticated else []
    # 6.5: a caller's own swaps (either side), including unconsented ones —
    # they are private to the two teachers, so they never appear in the queue.
    my_swaps = []
    if names:
        my_swaps = list(ChangeRequest.objects.filter(
            kind="swap", teacher__in=names) | ChangeRequest.objects.filter(
            kind="swap", counterpart_teacher__in=names))[:10]
        for swap in my_swaps:
            swap.can_consent = swap.status == "pending" and swap.counterpart_teacher in names
    return render(request, "requests.html", {"requests": _visible_requests(request),
                                             "my_swaps": my_swaps,
                                             "can_write": _can_write(request)})


def _requests_grid(request):
    """The queue fragment both single and bulk decisions swap back in."""
    return render(request, "partials/requests_grid.html",
                  {"requests": _visible_requests(request), "can_write": _can_write(request)})


def request_decide(request, pk: int, status: str):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    # Two gates, both required, and they answer different questions.
    # can_view_request = "may this caller SEE this row" (department scope);
    # the write role = "may anyone decide it" (locked domain rule: Admin/HR).
    # The second one is not redundant: the predicate lets a teacher see their
    # OWN request, so on its own it would let them approve it.
    if not _can_write(request):
        return _forbidden_response(request)
    try:
        change = services.decide_change_request(getattr(request, "user", None), pk, status)
    except services.NotVisible:
        return _hidden_change_request(request, pk)
    messages.success(request, f"Request {change.pk} {status}.")
    return _requests_grid(request)


BULK_DECIDE_MAX = 100  # one POST, one audit burst; larger queues arrive in batches


def request_bulk_decide(request):
    """Approve or reject several pending requests in one queue round-trip.

    Every id goes through `services.decide_change_request`, so visibility,
    write-role, audit and notification rules are exactly the single-row ones.
    Rows the caller cannot see, and rows already decided, are skipped instead of
    aborting the batch — a stale page (someone decided one of these rows in
    another tab) should not cost the admin the rest of the selection.
    """
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    if not _can_write(request):
        return _forbidden_response(request)
    decision = (request.POST.get("decision") or "").strip()
    if decision not in ("approved", "rejected"):
        messages.error(request, "Choose approve or reject.")
        return _requests_grid(request)
    raw_ids = request.POST.getlist("ids")
    if not raw_ids:
        messages.error(request, "Select at least one request first.")
        return _requests_grid(request)
    decided = skipped = 0
    seen = set()
    for raw in raw_ids[:BULK_DECIDE_MAX]:
        try:
            pk = int(raw)
        except (TypeError, ValueError):
            skipped += 1
            continue
        if pk in seen:
            continue
        seen.add(pk)
        change = services.visible_change_request(getattr(request, "user", None), pk)
        if change is None or change.status != "pending":
            skipped += 1
            continue
        try:
            services.decide_change_request(getattr(request, "user", None), pk, decision)
        except services.NotVisible:
            skipped += 1
            continue
        decided += 1
    skipped += max(0, len(raw_ids) - BULK_DECIDE_MAX)
    if decided:
        note = f" {skipped} skipped." if skipped else ""
        messages.success(request, f"{decided} request(s) {decision}.{note}")
    else:
        messages.error(request, "Nothing to decide — the selected requests were "
                                "already handled or are not visible to you.")
    return _requests_grid(request)


def publish_page(request):
    user = getattr(request, "user", None)
    scope = _department_scope(user)
    # The placement table reads the published snapshot too, so it takes the same
    # scope: without it this page would filter the drafts list and then show the
    # published timetable of whichever department happened to publish last.
    label, placements = _flag_placements(scope)
    # A published snapshot is a full week (1,022 assignment rows sit in the table
    # today), so the placement list pages rather than rendering the whole thing.
    pages = paginate(placements, request, key="placements")
    return render(request, "publish.html", {"drafts": _versions("draft", user), "published": _versions("published", user),
                                            "flag_label": label, "can_write": _can_write(request), **pages})


def _versions(state: str, user=None) -> list:
    """TimetableVersion rows in `state` that `user` may read.

    The publish page is a department-scoped read like the other two: a version's
    displayed name is "<semester>/<department>", so an unfiltered list hands one
    department's draft names and publish timestamps to every other department.

    `user=None` resolves to no department and therefore to no rows, fail-closed
    for the same reason as teacher_rows().
    """
    scope = _department_scope(user)
    queryset = TimetableVersion.objects.filter(state=state).order_by("-id")
    if scope is None:
        return [_version_row(version) for version in queryset]
    return [_version_row(version) for version in (queryset.filter(department=scope) if scope else queryset.none())]


def _version_row(version) -> dict:
    # `updated_at` feeds the publish button's expected-version check (P1.1);
    # `publish_key` is a per-render idempotency key, so a double-clicked or
    # retried Publish POST replays instead of re-solving and re-publishing.
    return {"id": version.pk, "type": "version", "name": f"{version.semester}/{version.department}",
            "details": version.created_at.strftime("%Y-%m-%d %H:%M") if version.created_at else "—",
            "status": version.state,
            "updated_at": version.updated_at.isoformat() if version.updated_at else "",
            "publish_key": uuid.uuid4().hex}


@require_write_role(refusal="html")  # view-level gate, not only the middleware
def publish_version(request, pk: int):
    """Publish, superseding the previous version for this term by ARCHIVING it.

    The write, the transaction boundary around it (state transition, idempotency
    key, expected-version check, durable publish event, post-commit webhook) and
    the fix-#20 concurrency handling are documented where they live:
    `scheduler/services.py::publish_version`. This view adds the request shape:
    `expected_updated_at` (hidden field stamped at render) and the
    `Idempotency-Key` header (or `idempotency_key` field).

    `department_scoped=1` publishes this department alone, planning around the
    other departments' live snapshots (`services.publish_version`). It is an
    opt-in action, not a mode the page remembers: the whole-term publish stays
    the default, because that is what a term's FIRST publish has to be.
    """
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    key = (request.headers.get("Idempotency-Key")
           or request.POST.get("idempotency_key") or "").strip() or None
    scoped = (request.POST.get("department_scoped") or "").strip() in {"1", "true", "on"}
    try:
        version, placed, conflicts, how = services.publish_version(
            pk,
            expected_updated_at=request.POST.get("expected_updated_at") or None,
            idempotency_key=key,
            user=getattr(request, "user", None),
            department_scoped=scoped,
        )
    except services.NotFound as exc:
        # includes an out-of-department version, which must look missing (H-2)
        raise Http404(str(exc)) from None
    except services.PublishConflict:
        # unique_published_per_term fired: a concurrent publish won and the
        # service's atomic block has already rolled back, so nothing is
        # half-published here. Reload, never retry — a retry would archive the
        # winner's version.
        messages.error(request, "Another publish for this semester/department just "
                                "completed — reload to see it.")
        if request.headers.get("HX-Request"):
            response = HttpResponse(status=204)
            response["HX-Redirect"] = reverse("ui:publish_page")
            return response
        return redirect("ui:publish_page")
    except services.VersionConflict:
        # The draft changed since this page rendered (expected-version check).
        # Reload, review the current snapshot, then publish.
        messages.error(request, "This draft changed since the page loaded — reload, "
                                "review, then publish again.")
        if request.headers.get("HX-Request"):
            response = HttpResponse(status=204)
            response["HX-Redirect"] = reverse("ui:publish_page")
            return response
        return redirect("ui:publish_page")
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    except services.DomainError as exc:
        # Pre-publish validation refused (or the row is not a draft). Nothing
        # was published; the wording is the bare domain list.
        messages.error(request, f"Not published — {exc}")
        if request.headers.get("HX-Request"):
            response = HttpResponse(status=204)
            response["HX-Redirect"] = reverse("ui:publish_page")
            return response
        return redirect("ui:publish_page")
    if how != "idempotent replay":
        _maybe_notify(request, "NOTIFY_ON_PUBLISH",
                      lambda to: notify_publish(f"{version.semester}/{version.department}", to))
    messages.success(request, f"{version.semester}/{version.department} published "
                              f"({placed} placed, {conflicts} conflicts — {how}).")
    response = HttpResponse(status=204)
    response["HX-Redirect"] = reverse("ui:publish_page")
    return response


def validate_draft_page(request, pk: int):
    """P1.3 — Validate Draft: snapshot integrity for one version, read-only.

    Same department scope as the publish page's listing: a version a caller
    cannot see is a 404 (hide-don't-confirm), not a validation report.
    """
    version = get_object_or_404(TimetableVersion, pk=pk)
    scope = _department_scope(getattr(request, "user", None))
    if scope is not None and scope != (version.department or ""):
        raise Http404("No TimetableVersion matches the given query.")
    result = services.validate_draft(version)
    audit("validate_draft", "TimetableVersion", pk,
          f"{len(result['hard'])} hard, {len(result['warnings'])} warnings")
    return render(request, "partials/publish_validate.html",
                  {"version": version, "result": result, "can_write": _can_write(request)})


def publish_scorecard_view(request, pk: int):
    """Council F5 — publish-readiness scorecard for one draft, read-only.

    Same department scope as the Validate Draft page it sits beside
    (hide-don't-confirm); audited like it, since both record the operator's
    pre-publish diligence. No publish side-effects: nothing here mutates.
    """
    version = get_object_or_404(TimetableVersion, pk=pk)
    scope = _department_scope(getattr(request, "user", None))
    if scope is not None and scope != (version.department or ""):
        raise Http404("No TimetableVersion matches the given query.")
    card = services.publish_scorecard(version)
    audit("publish_scorecard", "TimetableVersion", pk,
          f"score {card['score']}, {len(card['hard'])} hard, {len(card['warnings'])} warnings")
    return render(request, "partials/publish_scorecard.html",
                  {"version": version, "card": card, "can_write": _can_write(request)})


def lint_draft_page(request, pk: int):
    """1.7 — the pre-publish lint results page for one version (full page).

    Read-only, with the same scoping and audit precedent as Validate and
    Readiness: a version a caller cannot see is a 404 (hide-don't-confirm),
    and the run is recorded as the operator's pre-publish diligence. The
    service runs recurrence.build_report over the draft's weekly pattern plus
    the rules-API session validator; this view only renders it.
    """
    version = get_object_or_404(TimetableVersion, pk=pk)
    scope = _department_scope(getattr(request, "user", None))
    if scope is not None and scope != (version.department or ""):
        raise Http404("No TimetableVersion matches the given query.")
    report = services.lint_draft(version)
    counts = report["counts"]
    issues = (counts["room_conflicts"] + counts["instructor_conflicts"]
              + counts["student_conflicts"] + counts["warnings"]
              + len(report["rule_issues"]))
    audit("lint_draft", "TimetableVersion", pk, f"{issues} issues")
    course_of = {s.code: s.course for s in Session.objects.all()}
    teacher_of = {s.code: (s.teacher or "") for s in Session.objects.all()}
    room_label = {r.code: (r.name or r.code) for r in Room.objects.all()}

    def _pair_rows(pairs, lead):
        # same row shape the term page renders, so lint reads like /schedule/
        return [{"date": p["date"], "lead": lead(p),
                 "a_course": course_of.get(p["a_session"], p["a_session"]),
                 "b_course": course_of.get(p["b_session"], p["b_session"]),
                 "a": f"{p['a_start']}\u2013{p['a_end']}",
                 "b": f"{p['b_start']}\u2013{p['b_end']}"}
                for p in pairs]

    return render(request, "lint.html", {
        "version": version, "report": report,
        "course_of": course_of, "teacher_of": teacher_of, "room_label": room_label,
        "conflict_rows": {
            "room": _pair_rows(report["conflicts"]["room"],
                               lambda p: room_label.get(p["a_room"] or "",
                                                        p["a_room"] or "unassigned")),
            "instructor": _pair_rows(report["conflicts"]["instructor"],
                                     lambda p: p["detail"].removeprefix("instructor ")),
            "student": _pair_rows(report["conflicts"]["student"],
                                  lambda p: p["detail"].removeprefix("student ")),
        },
        "warning_rows": [
            {"kind": w["kind"], "course": course_of.get(w["session_id"], w["session_id"]),
             "room": room_label.get(w.get("room_id") or "", ""), "detail": w["detail"]}
            for w in report["warnings"]
        ],
        "rule_rows": [{"session_id": r["session_id"],
                       "course": course_of.get(r["session_id"], r["session_id"]),
                       "errors": r["errors"]} for r in report["rule_issues"]],
        "can_write": _can_write(request),
    })


@require_write_role(refusal="html")  # view-level gate, not only the middleware
def archive_version(request, pk: int):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    try:
        version = services.archive_version(pk, user=getattr(request, "user", None))
    except services.NotFound as exc:
        # includes an out-of-department version, which must look missing (H-2)
        raise Http404(str(exc)) from None
    messages.success(request, f"{version.semester}/{version.department} archived (history kept).")
    response = HttpResponse(status=204)
    response["HX-Redirect"] = reverse("ui:publish_page")
    return response


def data_provenance(values) -> str:
    """One honest label for a set of exported rows: MOCK or OFFICIAL.

    Derived from the stored windows, never hardcoded: a window whose label or
    source says OFFICIAL counts as official, everything else is MOCK. Printed
    into CSV/ICS/PDF, because the on-screen MOCK badge does not travel with a
    downloaded file (risk 1, docs/risk_log.md).
    """
    text = " ".join(str(value or "") for value in values).upper()
    return "OFFICIAL" if "OFFICIAL" in text else "MOCK"


def provenance_line(value: str) -> str:
    """Human-facing sentence for an email body or a printed card.

    Kept out of export/*.py: P62 (A0) froze those modules machine-clean, so the
    wording lives with the views that show it to a person.
    """
    kind = ("recorded as official in the app" if value == "OFFICIAL"
            else "seeded demo data, never an official timetable")
    return f"Provenance: {value} — {kind}."


def _export_provenance(request=None, department: str | None = None) -> str:
    """MOCK/OFFICIAL for the windows behind an export (see data_provenance)."""
    from scheduler.models_windows import RoomWindow
    if department is None and request is not None:
        department = _department_scope(getattr(request, "user", None))
    rows = RoomWindow.objects.all()
    if department:
        rows = rows.filter(room__home_dept=department)
    return data_provenance([f"{row.applies_to} {row.source}" for row in rows])


def list_filter_options(user=None) -> dict:
    """Dropdown choices read from what the DB actually holds.

    Both pickers used to be hardcoded to 2024/2025 while the term is `fall-2026`
    and `2026-FALL`, and the views treat the value as a free label — so a stale
    choice silently matched nothing. Real values only: an empty list honestly
    means nothing is stored yet.
    """
    from scheduler.models_recurrence import Term
    from scheduler.models_section import Section

    versions = TimetableVersion.objects.all()
    scope = _department_scope(user)
    if scope:
        versions = versions.filter(department=scope)
    semesters = {row["semester"] for row in versions.values("semester")}
    semesters |= {term.name for term in Term.objects.all()}
    departments = {row["department"] for row in versions.values("department")}
    departments |= {code for code, in Section.objects.values_list("department").distinct()}
    departments |= {code for code, in Room.objects.values_list("home_dept").distinct()}
    return {"semesters": sorted(value for value in semesters if value),
            "departments": sorted(value for value in departments if value)}


def export_page(request):
    # P1.4 + audit: the version selector is a department-scoped read like the
    # publish page — a version's name is "<semester>/<department>", so an
    # unfiltered list would let one department see (and export) another's
    # snapshots. Unrestricted scope (admin/staff) sees every row.
    scope = _department_scope(getattr(request, "user", None))
    queryset = TimetableVersion.objects.order_by("-id")
    if scope is not None:
        queryset = queryset.filter(department=scope) if scope else queryset.none()
    versions = [{"id": v.pk, "label": f"{v.semester}/{v.department}", "state": v.state}
                for v in queryset]
    return render(request, "export.html", {"can_write": _can_write(request),
                                            **list_filter_options(getattr(request, "user", None)),
                                           "export_versions": versions})


_solver_request_from_db = solver_request_from_db  # A1's single implementation


def _published_version(semester: str | None = None, department: str | None = None):
    """Global-latest published, or the (semester, department) one when scoped (P30)."""
    query = TimetableVersion.objects.filter(state="published")
    if semester is not None:
        query = query.filter(semester=semester)
    if department is not None:
        query = query.filter(department=department)
    return query.order_by("-id").first()


def _published_label(semester: str | None = None, department: str | None = None) -> str:
    latest = _published_version(semester, department)
    return f"{latest.semester}/{latest.department}" if latest else "draft"


def _saved_assignments(semester: str | None = None, department: str | None = None,
                       version_pk: int | None = None) -> tuple[str | None, list | None]:
    """The published version's persisted rows, or (None, None) when nothing is saved.

    Exports prefer the snapshot: publishing solved and stored the rows, so the
    export shows exactly what was published. The live-solve fallback exists only
    for the draft workflow (no published version yet) and is labelled as such.

    P30: (semester, department) scopes to that term's published version so a
    dual-published DB exports each dept's own snapshot; no args = global-latest
    (today's behavior).

    P1.4: `version_pk` pins the export to ONE version row — the export page's
    version selector. A non-published pin (draft/archived) is allowed but the
    label says DRAFT, so a draft export can never be mistaken for the published
    snapshot. An unknown pk falls through to the default resolution.
    """
    if version_pk is not None:
        published = (TimetableVersion.objects.filter(pk=version_pk)
                     .prefetch_related("assignments").first())
        if published is None:
            return None, None
        label = f"{published.semester}/{published.department}"
        if published.state != "published":
            label += " (DRAFT)"
    else:
        published = _published_version(semester, department)
        if published is None:
            return None, None
        label = f"{published.semester}/{published.department}"
    # Solver-shaped rows: export/build.py's `build()` expects exactly these keys.
    rows = [
        {"session_id": a.session_id, "day": a.day, "start": a.start, "end": a.end,
         "room_id": a.room_id, "part_index": a.part_index}
        for a in published.assignments.all()
    ]
    return label, rows


def _export_version_pk(request) -> int | None:
    """The `?version=` pin from the export page's selector, or None.

    Audit (P1.4): the pin is also an authorization boundary — exporting a
    pinned version is a department-scoped read, so a pin pointing at another
    department's version is a 404 (fail closed), never that snapshot's rows.
    Unrestricted scope (admin/staff) may pin anything. All six export views
    resolve the pin through here, so the check holds for every one of them.
    """
    raw = (request.GET.get("version") or "").strip()
    try:
        pk = int(raw) if raw else None
    except ValueError:
        raise Http404("No TimetableVersion matches the given query.") from None
    if pk is not None:
        scope = _department_scope(getattr(request, "user", None))
        department = (TimetableVersion.objects.filter(pk=pk)
                      .values_list("department", flat=True).first())
        if department is None or (scope is not None and (not scope or department != scope)):
            raise Http404("No TimetableVersion matches the given query.")
    return pk


def _export_saved_assignments(request):
    """Apply the same read scope to pinned and default exports."""
    pk = _export_version_pk(request)
    scope = _department_scope(getattr(request, "user", None))
    if scope == "":
        return None, None
    label, rows = _saved_assignments(department=scope, version_pk=pk)
    if scope is not None and rows is not None:
        # Existing publications may contain a whole-institution solve. A
        # version's department alone must not expose another faculty's rows.
        visible = set(services.visible_sessions(request.user).values_list("code", flat=True))
        rows = [row for row in rows if row["session_id"] in visible]
    return label, rows


def _export_solver_request(request):
    """The draft fallback must obey the caller's department too."""
    scope = _department_scope(getattr(request, "user", None))
    if scope == "":
        return {"sessions": [], "rooms": [], "change_requests": []}
    payload = _solver_request_from_db()
    if scope is not None:
        visible = set(services.visible_sessions(request.user).values_list("code", flat=True))
        payload["sessions"] = [row for row in payload["sessions"] if row["id"] in visible]
    return payload


GRID_DAY_START_MIN = 8 * 60  # mirrors solver/grid.py DAY_START_MIN (data, not import)
GRID_SLOT_MIN = 30


def _assign_week_lanes(blocks: list) -> None:
    """Give each block a `lane` and its day a `lanes` count (interval colouring).

    Two classes whose half-open row ranges [row, row + span) overlap must not paint
    on top of each other, so on every day they take different lanes and the CSS
    lays the lanes side by side. This is overlap, not "same start time": a 09:00-10:30
    and a 10:00-11:00 class clash although they start apart.

    Per day, blocks are taken in (row, span, title) order and each gets the smallest
    lane whose last block has already ended — the classic greedy that uses the fewest
    lanes. `lanes` is the number of lanes that day used (>= 1). Days never share a
    count, so a Monday clash cannot narrow Tuesday. Pure and in place: it sets two
    keys, never adds, drops or reorders blocks, so it honours whatever `days` the
    caller asked for (the draft editor passes 7).
    """
    by_day: dict = {}
    for block in blocks:
        by_day.setdefault(block["day"], []).append(block)
    for day_blocks in by_day.values():
        day_blocks.sort(key=lambda b: (b["row"], b["span"], str(b.get("title") or "")))
        lane_ends: list[int] = []  # lane_ends[i]: first free row after lane i's last block
        for block in day_blocks:
            start, end = block["row"], block["row"] + block["span"]
            for lane, lane_end in enumerate(lane_ends):
                if lane_end <= start:
                    lane_ends[lane] = end
                    block["lane"] = lane
                    break
            else:
                block["lane"] = len(lane_ends)
                lane_ends.append(end)
        lanes = max(1, len(lane_ends))
        for block in day_blocks:
            block["lanes"] = lanes


def _weekgrid_category(session_id: str, title: str) -> int:
    """Stable categorical hue bucket (0–7) from course/session code — not a status carrier."""
    key = (session_id or title or "X")[:4].upper()
    return sum(ord(c) for c in key) % 8


def build_weekgrid(rows: list, courses: dict, room_types: dict, *, days: int = 5,
                   room_names: dict | None = None) -> dict:
    """Solver-shaped assignment rows -> weekgrid partial dict (pure, Mon-Fri).

    `courses`: session_id -> course name; `room_types`: room_id -> theory/lab;
    `room_names`: room_id -> display name (falls back to the code when empty or
    equal to it). Lookups are caller-owned bulk dicts (P75: no per-row queries
    in here). Rows outside Mon-Fri or the 08:00-18:00 grid are dropped (solver
    never emits them; the drop is fail-safe, never silent-moved).
    """
    room_names = room_names or {}
    slots = [f"{(GRID_DAY_START_MIN + i * GRID_SLOT_MIN) // 60:02d}:"
             f"{(GRID_DAY_START_MIN + i * GRID_SLOT_MIN) % 60:02d}"
             for i in range(20)]
    blocks = []
    for row in rows:
        day = row.get("day")
        start = _minutes(row.get("start"))
        end = _minutes(row.get("end"))
        if not isinstance(day, int) or day < 0 or day >= days or start is None or end is None:
            continue
        slot = (start - GRID_DAY_START_MIN) // GRID_SLOT_MIN
        if slot < 0 or start >= 18 * 60:
            continue
        span = max(1, round((end - start) / GRID_SLOT_MIN))
        room_id = row.get("room_id", row.get("room", ""))
        session_id = row.get("session_id", row.get("session", ""))
        room_name = (room_names.get(room_id) or "").strip()
        room_label = room_name if room_name and room_name != room_id else room_id
        blocks.append({
            "day": day, "row": slot + 2, "span": span,
            "session_id": session_id,
            "title": courses.get(session_id, session_id),
            "subtitle": f"{row.get('start')}-{row.get('end')} · {room_label}",
            "kind": room_types.get(room_id, "theory"),
            "merged": False, "substitute": row.get("substitute_teacher"),
            "part_index": row.get("part_index"), "room_id": room_id,
            "room_name": room_label,
            "url": None,
            "cat": _weekgrid_category(session_id, courses.get(session_id, session_id)),
        })
    _assign_week_lanes(blocks)
    days_with = {b["day"] for b in blocks}
    today_idx = timezone.localdate().weekday()
    now_row = None
    if today_idx < days:
        now = timezone.localtime()
        mins = now.hour * 60 + now.minute
        if GRID_DAY_START_MIN <= mins < 18 * 60:
            now_row = (mins - GRID_DAY_START_MIN) // GRID_SLOT_MIN + 2
    return {
        "days": [{"index": d, "name": name} for d, name in enumerate(DAY_NAMES[:days])],
        "slots": slots, "blocks": blocks,
        "empty_days": [d for d in range(days) if d not in days_with],
        "today_col": today_idx if today_idx < days else None,
        "now_row": now_row,
    }


def timetable_grid(request):
    """Week-grid page for the published snapshot (Phase A2)."""
    label, saved = _saved_assignments()
    if label is None:
        return render(request, "grid.html", {"can_write": _can_write(request),
                                             "grid": None, "label": "draft"})
    courses = {s.code: s.course for s in Session.objects.all()}
    rooms = list(Room.objects.all())
    room_types = {r.code: r.type for r in rooms}
    room_names = {r.code: r.name for r in rooms}
    from scheduler.models_recurrence import TermEvent
    from datetime import timedelta
    today = timezone.localdate()
    monday = today - timedelta(days=today.weekday())
    saved = list(saved)
    for event in TermEvent.objects.filter(kind="booking", start_date__range=(monday, monday + timedelta(days=6))).select_related("room"):
        courses[event.code] = event.title
        saved.append({"session_id": event.code, "day": event.start_date.weekday(),
                      "start": event.start, "end": event.end,
                      "room_id": event.room.code if event.room else ""})
    return render(request, "grid.html", {"can_write": _can_write(request),
                                         "grid": build_weekgrid(saved, courses, room_types,
                                                                room_names=room_names),
                                         "label": label})


def export_csv(request):
    """Real CSV download: the pinned/published version's saved rows when one
    exists, otherwise a fresh solve of the current DB state (labelled draft).
    4.6: ?room=<code> narrows either flavour to one room's blocks."""
    label, saved = _export_saved_assignments(request)
    if label is not None:
        saved = _only_room(saved, request.GET.get("room"))
        audit("export", "TimetableVersion", label, f"{len(saved)} saved rows")
        response = HttpResponse(export_to_csv(saved, version=label), content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="timetable-{label}.csv"'
        return response

    # M-3: the fallback below runs a FULL solve of the whole database. A GET on a
    # download link must not be a compute button for every signed-in reader, so
    # it is a writer's preview of unpublished data; everyone else reads published
    # snapshots (D2) and gets the same honest answer as "nothing published".
    if not _can_write(request):
        return render(request, "partials/export_output.html", {
            "format": "CSV", "rows": 0, "version": "draft",
            "note": "nothing published yet — publish a draft first, then export",
        })

    from solver.engine import solve_current  # local import: solver is heavy, UI must load without it

    payload = _export_solver_request(request)
    if not payload["sessions"]:
        return render(request, "partials/export_output.html", {
            "format": "CSV", "rows": 0, "version": "draft",
            "note": "no sessions stored yet — add sessions first, then export",
        })
    result = solve_current(payload)
    assignments = _only_room(result["assignments"], request.GET.get("room"))
    audit("export", "Timetable", "draft-live-solve",
          f"{len(assignments)} rows, {len(result['conflicts'])} conflicts")
    response = HttpResponse(export_to_csv(assignments, version="draft"), content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="timetable-draft.csv"'
    return response


def export_csv_excel_safe(request):
    """B1-4 (L-3): the `/export/csv/` download, cells escaped for spreadsheets.

    Wraps `export_csv` so the rows, gates and audit row are the same; only the
    bytes of a CSV answer change. A non-CSV answer (nothing published) passes through.
    """
    from export.formats import excel_safe_csv

    response = export_csv(request)
    if not response.get("Content-Type", "").startswith("text/csv"):
        return response
    response.content = excel_safe_csv(response.content.decode()).encode()
    response["Content-Disposition"] = response["Content-Disposition"].replace(
        '.csv"', '-excel-safe.csv"')
    return response


def export_pdf(request):
    """Print-ready HTML timetable from the saved published rows (browser prints
    it to PDF; a binary writer would need an A0 library sign-off)."""
    label, saved = _export_saved_assignments(request)
    if label is None:
        return render(request, "partials/export_output.html", {
            "format": "PDF", "rows": 0, "version": "draft",
            "note": "nothing published yet — publish a draft first, then export",
        })
    audit("export", "TimetableVersion", label, f"{len(saved)} rows as print-ready HTML")
    response = HttpResponse(export_to_pdf(saved, version=label), content_type="text/html; charset=utf-8")
    response["Content-Disposition"] = f'inline; filename="timetable-{label}.html"'
    return response


def export_ics(request):
    """RFC 5545 calendar feed from the saved published rows (weekly recurring)."""
    label, saved = _export_saved_assignments(request)
    if label is None:
        return render(request, "partials/export_output.html", {
            "format": "ICS", "rows": 0, "version": "draft",
            "note": "nothing published yet — publish a draft first, then export",
        })
    saved = _only_teacher(saved, request.GET.get("teacher"))
    audit("export", "TimetableVersion", label, f"{len(saved)} rows as ICS")
    response = HttpResponse(export_to_ics(saved, version=label), content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="timetable-{label}.ics"'
    return response


def export_ics_subscribed(request, token):
    """P51 A0 wiring: sessionless per-teacher ICS via signed token (calendar apps can't log in)."""
    teacher = teacher_from(token)
    label, saved = _saved_assignments()
    if not teacher or label is None:
        return HttpResponse(status=404)
    saved = _only_teacher(saved, teacher)
    audit("export", "TimetableVersion", label, f"subscribed ICS for {teacher}: {len(saved)} rows")
    response = HttpResponse(export_to_ics(saved, version=label), content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="timetable-{label}.ics"'
    return response


def export_ics_room_subscribed(request, token):
    """4.6: sessionless per-room ICS via signed token — the room-centric twin of the
    per-teacher feed; calendar apps point a room display at this URL."""
    room_code = room_from(token)
    label, saved = _saved_assignments()
    if not room_code or label is None:
        return HttpResponse(status=404)
    rows = [r for r in saved if r.get("room_id") == room_code]
    audit("export", "TimetableVersion", label,
          f"subscribed room ICS for {room_code}: {len(rows)} rows")
    response = HttpResponse(export_to_ics(rows, version=label), content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="room-{room_code}-{label}.ics"'
    return response


# =============================================================================
# ENHANCED EXPORT (Phase 2)
# =============================================================================
def _enrich_rows(rows: list) -> list:
    """Add course / teacher / room_type to solver-shaped rows (they carry only codes).

    The enhanced exports used to print blank course and teacher and call every block
    "theory"; the data lives on Session and Room, joined here by code.
    """
    sessions = {s.code: s for s in Session.objects.filter(code__in={r["session_id"] for r in rows})}
    room_types = dict(Room.objects.filter(code__in={r["room_id"] for r in rows}).values_list("code", "type"))
    return [
        {**r, "course": sessions[r["session_id"]].course if r["session_id"] in sessions else "",
         "teacher": (sessions[r["session_id"]].teacher or "") if r["session_id"] in sessions else "",
         "room_type": room_types.get(r["room_id"], "theory")}
        for r in rows
    ]


def export_pdf_enhanced(request):
    """Enhanced professional PDF export with analytics (P1.4: honours ?version=)."""
    label, saved = _export_saved_assignments(request)
    if label is None:
        return render(request, "partials/export_output.html", {
            "format": "PDF", "rows": 0, "version": "draft",
            "note": "nothing published yet — publish a draft first, then export",
        })
    
    # Get filter options
    department = request.GET.get("department")
    semester = request.GET.get("semester")
    include_analytics = request.GET.get("analytics", "true").lower() == "true"
    
    from export.enhanced import build_professional_pdf_html
    
    html_content = build_professional_pdf_html(
        _enrich_rows(saved),
        version=label,
        department=department,
        semester=semester,
        include_analytics=include_analytics,
    )
    
    audit("export", "TimetableVersion", label, f"{len(saved)} rows as enhanced PDF")
    response = HttpResponse(html_content, content_type="text/html; charset=utf-8")
    filename = f"timetable-{label}-enhanced"
    if department:
        filename += f"-{department}"
    if semester:
        filename += f"-{semester}"
    filename += ".html"
    response["Content-Disposition"] = f'inline; filename="{filename}"'
    return response


def export_pdf_download(request):
    """Direct HTML-to-PDF download via print (browser handles conversion).
    P1.4: honours ?version= like the other exports."""
    label, saved = _export_saved_assignments(request)
    if label is None:
        return render(request, "partials/export_output.html", {
            "format": "PDF", "rows": 0, "version": "draft",
            "note": "nothing published yet — publish a draft first, then export",
        })
    
    from export.formats import build_pdf_html
    
    html_content = build_pdf_html(saved, version=label)
    response = HttpResponse(html_content, content_type="text/html; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="timetable-{label}.html"'
    return response


def export_enhanced_csv(request):
    """Enhanced CSV export with additional columns."""
    label, saved = _export_saved_assignments(request)
    if label is None:
        if not _can_write(request):  # M-3: same rule as export_csv
            return render(request, "partials/export_output.html", {
                "format": "CSV", "rows": 0, "version": "draft",
                "note": "nothing published yet — publish a draft first, then export",
            })
        from solver.engine import solve_current
        payload = _export_solver_request(request)
        if not payload["sessions"]:
            return render(request, "partials/export_output.html", {
                "format": "CSV", "rows": 0, "version": "draft",
                "note": "no sessions stored yet — add sessions first, then export",
            })
        result = solve_current(payload)
        saved = result["assignments"]
        label = "draft"  # live solve, nothing published: say so in the filename
    
    from export.enhanced import build_enhanced_csv
    
    csv_content = build_enhanced_csv(_enrich_rows(saved), version=label)
    audit("export", "Timetable", "enhanced-csv", f"{len(saved)} rows")
    response = HttpResponse(csv_content, content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="timetable-{label}-enhanced.csv"'
    return response


# --- S11-R4: disruption repair (`/reschedule/`) ------------------------------


RESCHEDULE_KINDS = (
    ("room_unavailable", "Room unavailable"),
    ("equipment_failure", "Equipment failure"),
    ("instructor_absent", "Instructor absent"),
    ("extra_class", "Extra class (place a new session)"),
)
# P1.5: extra_class is end-to-end now — the form collects the Session-shaped
# payload the solver contract wants, apply persists it as its own
# DisruptionEvent.event_type, and the placed block ships in the repaired draft
# snapshot (so exports carry it like any other row).


def _published_for_repair(department: str | None = None):
    query = TimetableVersion.objects.filter(state="published")
    if department is not None:
        query = query.filter(department=department)
    return query.order_by("-id").first()


def _reschedule_context(request, form=None) -> dict:
    # H-3: this header used to name whichever department published last while the
    # plan below ran against that same snapshot. Both now resolve through the
    # caller's department, so the form cannot advertise a foreign term either.
    scope = _department_scope(getattr(request, "user", None))
    sessions = Session.objects.exclude(teacher__isnull=True).exclude(teacher="")
    if scope is not None:
        sessions = sessions.filter(dept=scope)
    teachers = sorted({s.teacher for s in sessions})
    return {
        "can_write": _can_write(request),
        "published": _published_for_repair(scope),
        "rooms": Room.objects.order_by("code"),
        "teachers": teachers,
        "days": [(index, DAY_NAMES[index]) for index in range(5)],
        "kinds": RESCHEDULE_KINDS,
        "form": form or {},
    }


def _events_from_form(form) -> list:
    """One event per submit (bulk events land in P38). Bad ints surface as ValueError."""
    kind = form.get("kind", "")
    try:
        day = int(form.get("day", 0))
    except (TypeError, ValueError):
        day = -1  # the plan gate rejects it with a clean ContractError
    if kind in ("room_unavailable", "equipment_failure"):
        if form.get("whole_week") == "on":
            return [{"kind": kind, "room": form.get("room", ""), "days": [0, 1, 2, 3, 4]}]
        return [{"kind": kind, "room": form.get("room", ""), "day": day}]
    if kind == "instructor_absent":
        return [{
            "kind": kind,
            "teacher": form.get("teacher", ""),
            "day": day,
            "allow_day_move": form.get("allow_day_move") == "on",
        }]
    if kind == "extra_class":
        return [{
            "kind": kind,
            "session": {
                "id": (form.get("extra_code") or "").strip(),
                "course": (form.get("extra_course") or "").strip(),
                "teacher_id": (form.get("extra_teacher") or "").strip(),
                "duration_min": _extra_int(form, "extra_duration"),
                "is_merged": False,
                "section_ids": [s.strip() for s in (form.get("extra_sections") or "").split(",") if s.strip()],
                "combined_strength": _extra_int(form, "extra_strength"),
                "required_room_type": (form.get("extra_room_type") or "").strip() or None,
            },
        }]
    raise ValueError(f"unknown disruption kind {kind!r}")


def _extra_int(form, name: str) -> int:
    """Positive int from an extra-class form field; ValueError names the field."""
    raw = (form.get(name) or "").strip()
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name.removeprefix('extra_')} must be a number") from None
    if value <= 0:
        raise ValueError(f"{name.removeprefix('extra_')} must be a positive number")
    return value


def _display_changes(plan: dict) -> list:
    """Admin-facing rows: days as names, slot as one string (no bare ints in tables)."""

    def slot(obj):
        if not obj:
            return "—"
        return f"{DAY_NAMES[obj['day']]} {obj['start']}-{obj['end']} @ {obj['room_id']}"

    return [
        {
            "session_id": change["session_id"],
            "was": slot(change["from"]),
            "now": slot(change["to"]),
            "action": change["action"],
            "reason": change["reason"],
            "escalated": change.get("escalated", False),
        }
        for change in plan["changes"]
    ]


def reschedule_page(request):
    """Repair form. Read-only: the page itself never mutates."""
    return render(request, "reschedule.html", _reschedule_context(request))


@require_write_role(refusal="html")  # view-level gate, not only the middleware
def reschedule_preview(request):
    """POST-only plan against the published snapshot; renders the result partial."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if _department_scope(getattr(request, "user", None)) == "":
        # An account whose department cannot be resolved has no "its own"
        # snapshot; falling through would plan against another faculty's.
        return _forbidden_response(request)
    context = _reschedule_context(request, request.POST)
    try:
        plan = preview(_events_from_form(request.POST),
                       department=_department_scope(getattr(request, "user", None)))
    except (ContractError, RescheduleError, ValueError) as exc:
        context["error"] = str(exc)
        return render(request, "partials/reschedule_result.html", context)
    context["plan"] = plan
    context["display_changes"] = _display_changes(plan)
    total = plan["stats"]["total"]
    context["change_rate"] = round(100 * plan["stats"]["changed"] / total) if total else 0
    # Phase B: before/after mini-grids (same component as /grid/); moved
    # blocks outlined via wg-changed. Two bulk lookups, no per-row queries.
    _, saved = _saved_assignments(department=_department_scope(getattr(request, "user", None)))
    courses = {s.code: s.course for s in Session.objects.all()}
    rooms = list(Room.objects.all())
    room_types = {r.code: r.type for r in rooms}
    room_names = {r.code: r.name for r in rooms}
    changed_ids = {c["session_id"] for c in plan["changes"]}
    context["grid_before"] = build_weekgrid(saved or [], courses, room_types, room_names=room_names)
    grid_after = build_weekgrid(plan["assignments"], courses, room_types, room_names=room_names)
    for block in grid_after["blocks"]:
        if block["session_id"] in changed_ids:
            block["changed"] = True
    context["grid_after"] = grid_after
    # 3.2: qualified, free-at-that-slot substitute suggestions for every block
    # the absence left unplaced — the apply form's substitute_<session_id>
    # selects are built from exactly these.
    context["substitutes"] = services.substitute_suggestions(
        _events_from_form(request.POST), plan)
    audit(
        "reschedule_preview",
        "TimetableVersion",
        context["published"].pk,
        f"{plan['stats']['changed']} of {total} blocks would change",
    )
    return render(request, "partials/reschedule_result.html", context)


@require_write_role(refusal="html")  # view-level gate, not only the middleware
def reschedule_apply(request):
    """POST-only: apply the previewed events → NEW draft → redirect to publish."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if _department_scope(getattr(request, "user", None)) == "":
        # Same refusal as preview: no resolved department means the draft would
        # be minted against an arbitrary faculty's published snapshot.
        return _forbidden_response(request)
    # 3.2: substitute_<session_id> selects ride along with the same events the
    # preview planned; empty choices mean "no substitute for that block".
    substitutes = {key.removeprefix("substitute_"): value.strip()
                   for key, value in request.POST.items()
                   if key.startswith("substitute_") and value.strip()}
    try:
        draft, stats = services.apply_reschedule(
            _events_from_form(request.POST), substitutes=substitutes or None,
            department=_department_scope(getattr(request, "user", None)))
    except (ContractError, RescheduleError, ValueError) as exc:
        messages.error(request, f"Reschedule failed: {exc}")
        if request.headers.get("HX-Request"):
            response = HttpResponse(status=204)
            response["HX-Redirect"] = reverse("ui:reschedule_page")
            return response
        return redirect("ui:reschedule_page")
    _maybe_notify(request, "NOTIFY_ON_REPAIR",
                  lambda to: notify_repair_applied(f"{draft.semester}/{draft.department}", stats["changed"], stats["total"], to))
    # 2.1: the acting user's inbox receipt (the email above is the legacy
    # acting-user channel; deliver_notification with email=None is in-app only
    # and honors the master switch + matrix row the same way).
    services.deliver_notification(
        getattr(request, "user", None), "repair",
        title=f"Repair draft created for {draft.semester}/{draft.department}",
        body=f"{stats['changed']} of {stats['total']} blocks changed — review and publish it.",
        url=reverse("ui:publish_page"))
    messages.success(
        request,
        f"Repair draft created ({stats['changed']} of {stats['total']} blocks changed) — review and publish it.",
    )
    if request.headers.get("HX-Request"):
        response = HttpResponse(status=204)
        response["HX-Redirect"] = reverse("ui:publish_page")
        return response
    return redirect("ui:publish_page")


@require_write_role(refusal="html")
def reschedule_auto_apply(request):
    """POST-only (B1): auto-assign qualified substitutes and mint the repair
    draft in one click — the same events the preview planned, no manual
    candidate picking. Approval stays the publish gate; this never publishes."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    department = _department_scope(getattr(request, "user", None))
    if department == "":
        return _forbidden_response(request)
    try:
        result = services.disruption_auto_repair(
            getattr(request, "user", None), _events_from_form(request.POST),
            department=department)
    except (ContractError, RescheduleError, ValueError) as exc:
        messages.error(request, f"Auto-repair failed: {exc}")
        if request.headers.get("HX-Request"):
            response = HttpResponse(status=204)
            response["HX-Redirect"] = reverse("ui:reschedule_page")
            return response
        return redirect("ui:reschedule_page")
    stats = result["stats"]
    substitutes, uncovered = result["substitutes"], result["uncovered"]
    detail = "; ".join(f"{sid} -> {teacher}" for sid, teacher in substitutes.items())
    message = (f"Auto-repair draft created ({stats['changed']} of {stats['total']} blocks changed)"
               + (f"; substitutes: {detail}" if detail else "; no qualified free substitute found")
               + (f"; {len(uncovered)} block(s) uncovered — review before publishing."
                  if uncovered else " — review and publish it."))
    messages.success(request, message)
    if request.headers.get("HX-Request"):
        response = HttpResponse(status=204)
        response["HX-Redirect"] = reverse("ui:publish_page")
        return response
    return redirect("ui:publish_page")


# --- P17: bulk import page (/import/) ---------------------------------------

IMPORT_TTL = 600  # preview token lifetime in seconds; confirm consumes it once

IMPORT_KINDS = ("rooms", "sessions", "teachers", "sections", "enrollments")


def import_page(request):
    """Upload cards. Read-only: preview validates, apply writes."""
    return render(request, "import.html", {"kinds": IMPORT_KINDS,
                                           "can_write": _can_write(request)})


def import_preview(request, kind):
    """POST-only multipart upload -> dry-run report partial; bytes stay server-side."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    try:
        services.import_spec(kind)
    except ValueError as exc:
        return render(request, "partials/import_result.html", {"kind": kind, "error": str(exc)})
    upload = request.FILES.get("csv")
    if upload is None:
        return render(request, "partials/import_result.html", {"kind": kind, "error": "choose a file first"})
    from scheduler import file_ingest
    try:
        raw = file_ingest.to_csv_bytes(upload.name, upload.read())
    except file_ingest.IngestError as exc:
        return render(request, "partials/import_result.html", {"kind": kind, "error": str(exc)})
    ok, bad, teachers, error = services.validate_import(kind, raw)
    context = {"kind": kind, "ok": len(ok), "bad": bad[:50], "rejected": len(bad),
               "more": max(0, len(bad) - 50), "teachers": teachers, "error": error or None,
               "diff": services.preview_diff(kind, ok),
               "can_write": _can_write(request)}
    if not error:
        context["token"] = secrets.token_hex(16)
        cache.set(f"import:{kind}:{context['token']}", raw, IMPORT_TTL)
    audit("import_preview", kind, upload.name, f"{len(ok)} ok, {len(bad)} rejected")
    return render(request, "partials/import_result.html", context)


def import_apply(request, kind):
    """POST-only: re-validate the stored bytes, then write via call_command --confirm."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if not _can_write(request):
        return _forbidden_response(request)
    try:
        services.import_spec(kind)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("ui:import_page")
    key = f"import:{kind}:{request.POST.get('token', '')}"
    raw = cache.get(key)
    cache.delete(key)  # one-time: re-posting the token never re-writes
    if raw is None:
        messages.error(request, "Import expired — upload the CSV again.")
        return redirect("ui:import_page")
    try:
        actor = request.user.username if getattr(request, "user", None) \
            and request.user.is_authenticated else "web"
        written, rejected, batch_id = services.apply_import(kind, raw, actor=actor)
    except services.DomainError as exc:
        messages.error(request, f"Import refused: {exc.errors[0]}")
        return redirect("ui:import_page")
    if request.headers.get("HX-Request"):
        return render(request, "partials/import_done.html", {
            "kind": kind, "written": written, "rejected": rejected,
            "batch_id": batch_id, "can_write": True})
    messages.success(request, f"Imported {written} {kind} ({rejected} rows rejected).")
    return redirect("ui:rooms" if kind == "rooms" else "ui:sessions")


# --- 4.3: import batches (every import stamps one; rollback per batch) -------

def import_batches(request):
    """Browse import batches, newest first, with the undo affordance."""
    if not _can_write(request):
        return _forbidden_response(request)
    from scheduler.models_import import ImportBatch
    return render(request, "import_batches.html", {
        "batches": ImportBatch.objects.all()[:50], "can_write": _can_write(request)})


def import_batch_undo(request, pk: int):
    """POST-only: roll a whole import back (updates restored, created rows deleted
    unless something else now uses them). Refuses while a published version exists."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if not _can_write(request):
        return _forbidden_response(request)
    try:
        result = services.undo_import(pk, user=getattr(request, "user", None))
    except services.DomainError as exc:
        messages.error(request, f"Rollback refused: {exc.errors[0]}")
        return redirect("ui:import_batches")
    messages.success(request, f"Batch #{pk} rolled back: {result['reverted']} reverted, "
                              f"{result['kept']} kept (in use), {result['gone']} already gone.")
    return redirect("ui:import_batches")


# --- 4.2: import column mapping (upload any header order, save templates) ----

def _mapping_from_post(request, header) -> dict:
    return {field: (request.POST.get(f"map_{field}", "") or "").strip() for field in header}


def import_map_page(request):
    """Mapping workspace: saved templates + upload-any-CSV flow."""
    if not _can_write(request):
        return _forbidden_response(request)
    from scheduler.models_import import ImportTemplate
    return render(request, "import_mapping.html", {
        "kinds": IMPORT_KINDS, "templates": ImportTemplate.objects.all(),
        "can_write": _can_write(request)})


def import_map_columns(request):
    """POST-only: store the upload behind a token, show the column-mapping editor.
    Kind arrives in the form (the editor doesn't exist yet, so no URL to carry it)."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if not _can_write(request):
        return _forbidden_response(request)
    kind = (request.POST.get("kind") or "").strip()
    try:
        header, _, _ = services.import_spec(kind)
    except ValueError as exc:
        return render(request, "partials/import_mapping.html", {
            "kind": kind, "error": str(exc), "can_write": _can_write(request)})
    upload = request.FILES.get("csv")
    if upload is None:
        return render(request, "partials/import_mapping.html", {
            "kind": kind, "error": "choose a CSV file first", "can_write": _can_write(request)})
    raw = upload.read()
    token = secrets.token_hex(16)
    cache.set(f"mapping:{kind}:{token}", raw, IMPORT_TTL)
    columns = []
    try:
        columns = next(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    except (UnicodeDecodeError, StopIteration):
        pass
    # Default to identity, or apply a saved mapping selected on the upload form.
    from scheduler.models_import import ImportTemplate
    template_id = (request.POST.get("template") or "").strip()
    template = ImportTemplate.objects.filter(pk=template_id, kind=kind).first() \
        if template_id.isdigit() else None
    if template_id and template is None:
        return render(request, "partials/import_mapping.html", {
            "kind": kind, "error": "saved template does not exist for this import kind",
            "can_write": True})
    selected = template.mapping if template is not None else {f: f for f in header}
    fields = [{"field": f,
               "picked": selected.get(f, "") if selected.get(f, "") in columns else ""}
              for f in header]
    audit("import_map_upload", kind, upload.name, f"{len(columns)} columns")
    return render(request, "partials/import_mapping.html", {
        "kind": kind, "token": token, "columns": columns, "fields": fields,
        "can_write": _can_write(request)})


def import_map_preview(request, kind):
    """POST-only: apply the chosen mapping, dry-run the mapped CSV, cache it for Apply."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if not _can_write(request):
        return _forbidden_response(request)
    try:
        header, _, _ = services.import_spec(kind)
    except ValueError as exc:
        return render(request, "partials/import_result.html", {"kind": kind, "error": str(exc)})
    token = request.POST.get("token", "")
    raw = cache.get(f"mapping:{kind}:{token}")
    if raw is None:
        return render(request, "partials/import_result.html", {
            "kind": kind, "error": "mapping session expired — upload the CSV again"})
    mapping = _mapping_from_post(request, header)
    try:
        mapped = services.apply_mapping(kind, raw, mapping)
    except services.DomainError as exc:
        return render(request, "partials/import_result.html",
                      {"kind": kind, "error": exc.errors[0]})
    ok, bad, teachers, error = services.validate_import(kind, mapped)
    context = {"kind": kind, "ok": len(ok), "bad": bad[:50], "rejected": len(bad),
               "more": max(0, len(bad) - 50), "teachers": teachers, "error": error or None,
               "can_write": _can_write(request), "mapped": True,
               "mapping": [(f, mapping.get(f, "")) for f in header]}
    if not error:
        context["token"] = secrets.token_hex(16)
        cache.set(f"import:{kind}:{context['token']}", mapped, IMPORT_TTL)
    audit("import_map_preview", kind, "mapped upload",
          f"{len(ok)} ok, {len(bad)} rejected")
    return render(request, "partials/import_result.html", context)


def import_template_save(request, kind):
    """POST-only: persist the posted mapping under a name for reuse."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if not _can_write(request):
        return _forbidden_response(request)
    try:
        header, _, _ = services.import_spec(kind)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("ui:import_map_page")
    try:
        services.save_import_template(kind, request.POST.get("name", ""),
                                      _mapping_from_post(request, header),
                                      user=getattr(request, "user", None))
    except services.DomainError as exc:
        messages.error(request, f"Template refused: {exc.errors[0]}")
        return redirect("ui:import_map_page")
    messages.success(request, f"Mapping template saved for {kind}.")
    return redirect("ui:import_map_page")


def import_template_delete(request, pk: int):
    """POST-only: remove a saved mapping template."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if not _can_write(request):
        return _forbidden_response(request)
    from scheduler.models_import import ImportTemplate
    template = ImportTemplate.objects.filter(pk=pk).first()
    if template is not None:
        name, kind = template.name, template.kind
        template.delete()
        audit("import_template_delete", kind, name, "mapping template removed")
        messages.success(request, f"Template {name!r} deleted.")
    return redirect("ui:import_map_page")


# --- 4.7: audit log viewer (dept-scoped, searchable, chain status) ------------

AUDIT_PAGE_SIZE = 100
# Verifying the hash chain walks (and re-hashes) every row, so a large log would
# make this page slower the longer the installation lives. Past this ceiling the
# page says the chain was not checked and names the command that does it.
AUDIT_CHAIN_VERIFY_MAX_ROWS = 200_000


def audit_page(request):
    """Searchable audit browse with inline chain-verification status.

    Admin-only (M-5): the log spans every department, so an HOD browsing it read
    other faculties' actors, entities and notes. The chain check runs once over
    the whole log; rows at or after the first break render as suspects
    (everything past a break is unverifiable), the badge names the first bad row
    either way.
    """
    if role_of(getattr(request, "user", None)) != "admin":
        return _forbidden_response(request)
    from django.db.models import Q
    from scheduler.models_audit import AuditLog, verify_chain

    rows = AuditLog.objects.order_by("-pk")
    q = (request.GET.get("q") or "").strip()
    entity = (request.GET.get("entity") or "").strip()
    dept = (request.GET.get("dept") or "").strip()
    if q:
        rows = rows.filter(Q(actor__icontains=q) | Q(action__icontains=q)
                           | Q(entity__icontains=q) | Q(entity_id__icontains=q)
                           | Q(note__icontains=q))
    if entity:
        rows = rows.filter(entity=entity)
    if dept:
        # Dept scoping where audit rows carry it: Room by home_dept, Section by
        # department (sessions have no dept column, so they stay unscoped).
        room_codes = set(Room.objects.filter(home_dept=dept).values_list("code", flat=True))
        section_codes = set(Section.objects.filter(department=dept).values_list("code", flat=True))
        rows = rows.filter(Q(entity="Room", entity_id__in=room_codes)
                           | Q(entity="Section", entity_id__in=section_codes))
    if request.GET.get("format") == "csv":
        response = HttpResponse(content_type="text/csv")
        response["Content-Disposition"] = 'attachment; filename="audit-log.csv"'
        writer = csv.writer(response)
        writer.writerow(["at", "actor", "action", "entity", "entity_id", "note"])
        for row in rows.iterator():
            writer.writerow([row.at.isoformat(), row.actor, row.action, row.entity,
                             row.entity_id, row.note])
        return response
    try:
        page = max(1, int(request.GET.get("page", 1)))
    except ValueError:
        page = 1
    total = rows.count()
    page_rows = list(rows[(page - 1) * AUDIT_PAGE_SIZE:page * AUDIT_PAGE_SIZE])
    log_rows = AuditLog.objects.count()
    chain_checked = log_rows <= AUDIT_CHAIN_VERIFY_MAX_ROWS
    broken = verify_chain() if chain_checked else None
    break_pk, break_reason = broken if broken else (None, "")
    for row in page_rows:
        row.suspect = bool(break_pk and row.pk >= break_pk)
    depts = sorted({*Room.objects.values_list("home_dept", flat=True).distinct(),
                    *Section.objects.values_list("department", flat=True).distinct()} - {""})
    entities = [e for e in AuditLog.objects.values_list("entity", flat=True).distinct().order_by("entity")]
    return render(request, "audit.html", {
        "rows": page_rows, "total": total, "page": page, "q": q, "entity": entity,
        "dept": dept, "depts": depts, "entities": entities,
        "pages": max(1, -(-total // AUDIT_PAGE_SIZE)),
        "chain_ok": chain_checked and broken is None, "chain_checked": chain_checked,
        "log_rows": log_rows,
        "break_pk": break_pk, "break_reason": break_reason,
        "can_write": _can_write(request)})


# --- 4.4: ERP drift queue (erp_sync_check --record fills it, this resolves) ---

def erp_drift_page(request):
    """Open drift rows: ERP says X / we say Y, with resolve actions."""
    if not _can_write(request):
        return _forbidden_response(request)
    from scheduler.models_erp import ErpDrift
    return render(request, "erp_drift.html", {
        "drifts": ErpDrift.objects.filter(status="open"), "can_write": _can_write(request)})


def erp_drift_resolve(request, pk: int):
    """POST-only resolve: `apply` writes the ERP erp_id onto our row; `ignore` closes it."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if not _can_write(request):
        return _forbidden_response(request)
    from django.db import transaction
    from django.utils import timezone as tz
    from scheduler.models_erp import ErpDrift
    with transaction.atomic():
        drift = ErpDrift.objects.select_for_update().filter(pk=pk, status="open").first()
        if drift is None:
            raise Http404("no such open drift")
        action = request.POST.get("action", "")
        if action == "apply":
            if drift.kind == "orphan":
                messages.error(request, f"{drift.entity} {drift.code} has no DB row to write "
                                        "— create it first, then rescan.")
                return redirect("ui:erp_drift_page")
            model = {"room": Room, "session": Session}.get(drift.entity)
            obj = model.objects.select_for_update().filter(code=drift.code).first() if model else None
            if obj is None:
                messages.error(request, f"{drift.entity} {drift.code} no longer exists.")
                return redirect("ui:erp_drift_page")
            if not drift.erp_value:
                messages.error(request, f"ERP supplied no value for {drift.entity} {drift.code}; "
                                        "correct the ERP export and rescan, or ignore this finding.")
                return redirect("ui:erp_drift_page")
            obj.erp_id = drift.erp_value
            obj.save(update_fields=["erp_id"])
            drift.status, drift.resolution = "resolved", "took ERP value"
            audit("erp_drift_apply", drift.entity, drift.code,
                  f"erp_id set to {drift.erp_value!r} from drift #{drift.pk}")
        elif action == "ignore":
            drift.status, drift.resolution = "ignored", "ignored"
            audit("erp_drift_ignore", drift.entity, drift.code, f"drift #{drift.pk} ignored")
        else:
            messages.error(request, "unknown action")
            return redirect("ui:erp_drift_page")
        drift.resolved_at = tz.now()
        drift.resolved_by = getattr(request, "user", None).username \
            if getattr(request, "user", None) and request.user.is_authenticated else "system"
        drift.save(update_fields=["status", "resolution", "resolved_at", "resolved_by"])
    messages.success(request, f"Drift for {drift.entity} {drift.code} {drift.status}.")
    return redirect("ui:erp_drift_page")


# --- P21: flag-from-placement → ChangeRequest queue --------------------------
# FLAG_REASONS itself now lives in services, beside the validation that enforces it
# (services.request_errors), so the four reasons the form offers and the four the
# validator accepts cannot drift apart.

def _flag_placements(department=None) -> tuple:
    """Latest published snapshot as flaggable rows (read-only; never edited here).

    `department` scopes the snapshot exactly the way _saved_assignments already
    scopes it (P30): None keeps the global-latest behaviour every other caller
    relies on, a code narrows it to that department's published version.
    """
    label, saved = _saved_assignments(department=department)
    if label is None:
        return None, []
    teachers = {s.code: (s.teacher or "") for s in Session.objects.all()}
    rows = []
    for a in saved:
        start, end = _minutes(a["start"]), _minutes(a["end"])
        rows.append({**a, "session": a["session_id"], "teacher": teachers.get(a["session_id"], ""),
                     "day_name": DAY_NAMES[a["day"]] if 0 <= a["day"] <= 6 else a["day"],
                     "duration": end - start if start is not None and end is not None else ""})
    return label, rows


def _day_name(value) -> str:
    """services.day_name, under the name this module has always used."""
    return services.day_name(value)


_FIND_A_TIME_CAP = 6


def _find_a_time(user, form: dict) -> dict | None:
    """Read-only "find a time" beside a flag: the teacher's published week and the
    nearest slots the solver's own `can_place` accepts for this class.

    Same sweep as the draft explainer (services.explain_block), but against the
    published snapshot, because a request is filed against what is live. Nothing
    is written, nothing is audited. None when there is nothing to anchor on (no
    session, a session the caller cannot see, or nothing published).
    """
    code = (form.get("session") or "").strip()
    if not code:
        return None
    session_row = services.visible_sessions(user).filter(code=code).first()
    if session_row is None:
        return None
    scope = _department_scope(user)
    try:
        version = published_version(None, scope or None)
    except RescheduleError:
        version = None
    if version is None:
        return None
    rows = list(version.assignments.all())
    mine = [row for row in rows if row.session_id == code]
    if not mine:
        return None
    try:
        want_day = int(form.get("cur_day") or form.get("day"))
    except (TypeError, ValueError):
        want_day = None
    want_start = (form.get("cur_start") or form.get("start") or "").strip()
    target = next((row for row in mine if row.day == want_day and row.start == want_start), mine[0])

    from solver.solver import _State
    from solver.types import normalize_request

    payload = normalize_request(solver_request_from_db())
    sessions = {item["id"]: item for item in payload["sessions"]}
    if code not in sessions:
        return None
    state = _State(payload)
    sibling_days = set()
    for row in rows:
        if row.pk == target.pk:
            continue
        if row.session_id == code:
            sibling_days.add(row.day)
        other = sessions.get(row.session_id)
        if other is not None:
            other = {**other, "teacher_id": row.substitute_teacher or other.get("teacher_id")}
            state.add(other, row.day, services.minutes(row.start), services.minutes(row.end), row.room_id)
    candidate = {**sessions[code], "teacher_id": target.substitute_teacher or sessions[code].get("teacher_id")}
    duration = services.minutes(target.end) - services.minutes(target.start)
    base_start = services.minutes(target.start)
    room_codes = list(Room.objects.order_by("code").values_list("code", flat=True))
    slots = []
    for day in range(7):
        if target.part_index is not None and day in sibling_days:
            continue                      # split parts stay on distinct days
        for start in range(8 * 60, 18 * 60 - duration + 1, 30):
            if day == target.day and start == base_start:
                continue                  # where it already is is not a suggestion
            for room in room_codes:
                if state.can_place(candidate, day, start, start + duration, room) is None:
                    slots.append({"day": day, "day_name": DAY_NAMES[day],
                                  "start": f"{start // 60:02d}:{start % 60:02d}", "room": room})
    slots.sort(key=lambda alt: (abs(alt["day"] - target.day),
                                abs(services.minutes(alt["start"]) - base_start), alt["room"]))
    total = len(slots)
    slots = slots[:_FIND_A_TIME_CAP]

    teacher = session_row.teacher or ""
    visible = {item.code: item for item in services.visible_sessions(user)}
    week_rows = [{"session_id": row.session_id, "day": row.day, "start": row.start, "end": row.end,
                  "room_id": row.room_id, "substitute_teacher": row.substitute_teacher}
                 for row in rows
                 if row.session_id in visible and teacher and (visible[row.session_id].teacher or "") == teacher]
    grid = None
    if week_rows:
        rooms = list(Room.objects.all())
        grid = build_weekgrid(week_rows, {c: item.course for c, item in visible.items()},
                              {r.code: r.type for r in rooms}, room_names={r.code: r.name for r in rooms})
    base = {key: form.get(key, "") for key in ("session", "teacher", "duration", "reason", "comment")}
    base.update(cur_day=target.day, cur_start=target.start, cur_room=target.room_id)
    for slot in slots:
        query = {**base, "day": slot["day"], "start": slot["start"], "room": slot["room"]}
        slot["href"] = reverse("ui:request_new") + "?" + urlencode(query)
        slot["chosen"] = (str(form.get("day")) == str(slot["day"]) and form.get("start") == slot["start"]
                          and form.get("room") == slot["room"])
    asking = (str(form.get("day")), form.get("start"), form.get("room")) != (
        str(target.day), target.start, target.room_id)
    return {"teacher": teacher, "course": session_row.course, "label": f"{version.semester}/{version.department}",
            "asking": asking,
            "current": {"day_name": DAY_NAMES[target.day] if 0 <= target.day <= 6 else target.day,
                        "start": target.start, "end": target.end, "room": target.room_id},
            "slots": slots, "total": total, "grid": grid}


def _flag_context(request, form) -> dict:
    data = {key: form.get(key, "") for key in
            ("session", "day", "start", "room", "teacher", "duration", "reason", "comment")}
    return {"form": data, "day_name": _day_name(data["day"]), "reasons": FLAG_REASONS,
            "can_write": _can_write(request),
            "find_a_time": _find_a_time(getattr(request, "user", None), form)}


def request_new(request):
    """GET-only flag form, prefilled from ?session=&day=&start=&room=&teacher=&duration=. Read-only."""
    return render(request, "request_form.html", _flag_context(request, request.GET))


def _request_errors(form) -> list:
    """Single validation path for flag submits (prefill never validates — it only echoes)."""
    return services.request_errors(form)


def request_create(request):
    """POST-only: a flag becomes a ChangeRequest row (status pending = queued). Placements untouched."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    form = request.POST
    errors = _request_errors(form)
    if errors:
        for error in errors:
            messages.error(request, f"Request not queued — {error}")
        return render(request, "request_form.html", _flag_context(request, form))
    duration = (form.get("duration") or "").strip()
    # `teacher` is free text on the form, so a caller could file a request under
    # ANOTHER teacher's name: it would land in that department's queue, be
    # invisible to its nominal owner (the predicate matches the caller's own
    # name) and be decided by an HOD who cannot resolve it back to a department.
    # services.resolve_request_teacher settles that: Admin/HOD still file on a
    # teacher's behalf (the form is prefilled from a placement); a teacher may
    # only ever file as themselves.
    change = services.create_change_request(
        teacher=form.get("teacher"),
        day=int(form.get("day")),
        start=form.get("start", ""),
        duration=int(duration) if duration else None,
        room=form.get("room", ""),
        session_code=(form.get("session") or "").strip(),
        kind=form.get("reason"),
        comment=(form.get("comment") or "").strip(),
        user=getattr(request, "user", None),
        can_write=_can_write(request),
    )
    _maybe_notify(request, "NOTIFY_ON_REQUEST",
                  lambda to: notify_request_waiting(change.pk, change.teacher, to))
    messages.success(request, f"Flag recorded — request {change.pk} is in the queue.")
    return redirect("ui:requests")


# --- P36: disruption history page (/ui/disruptions/) --------------------------

def _published_or_latest_draft(department: str | None = None):
    """The published version (or the most recent draft), scoped to a department."""
    published = TimetableVersion.objects.filter(state="published")
    drafts = TimetableVersion.objects.filter(state="draft")
    if department is not None:
        published = published.filter(department=department)
        drafts = drafts.filter(department=department)
    version = published.order_by("-id").first()
    return version or drafts.order_by("-id").first()


def disruptions_page(request):
    """GET-only: disruption history for the caller's published version.

    Department-scoped like the repair page (H-3): this used to show whichever
    faculty happened to publish last, including its teacher and room ids.
    """
    scope = _department_scope(getattr(request, "user", None))
    if scope == "":
        return _forbidden_response(request)
    version = _published_or_latest_draft(department=scope)
    if version is None:
        return render(request, "disruptions.html", {"version": None, "events": [],
                                                   "event_total": 0, "pager": None,
                                                   "can_write": _can_write(request)})
    events = version.disruption_events.all().order_by("created_at", "pk")
    return render(request, "disruptions.html", {
        "version": version,
        "event_total": events.count(),
        "can_write": _can_write(request),
        **paginate(events, request, key="events"),
    })


# --- P44: teacher "my timetable" (/ui/my/) -----------------------------------

def _teacher_names(user) -> list:
    """services.teacher_names — AppUser.own_names in P42 match order."""
    return services.teacher_names(user)


def my_timetable(request):
    """GET-only: the caller's own blocks from the published snapshot (never drafts)."""
    try:
        version = published_version(request.GET.get("semester") or None, request.GET.get("department") or None)
    except RescheduleError:
        version = None
    names, rows = _teacher_names(getattr(request, "user", None)), []
    grid_rows, courses = [], {}
    if version is not None and names:
        owned, sessions = set(names), {s.code: s for s in Session.objects.all()}
        courses = {code: s.course for code, s in sessions.items()}
        for a in version.assignments.all():
            session = sessions.get(a.session_id)
            if session is not None and (session.teacher or "") in owned:
                rows.append({"day": DAY_NAMES[a.day] if 0 <= a.day <= 6 else a.day, "start": a.start,
                             "end": a.end, "room": a.room_id, "course": session.course,
                             "session_id": a.session_id})
                grid_rows.append({"session_id": a.session_id, "day": a.day, "start": a.start,
                                  "end": a.end, "room_id": a.room_id,
                                  "substitute_teacher": a.substitute_teacher})
    grid = None
    if grid_rows:
        rooms = list(Room.objects.all())
        room_types = {r.code: r.type for r in rooms}
        grid = build_weekgrid(grid_rows, courses, room_types, room_names={r.code: r.name for r in rooms})
    # 3.9: how often the published week dodges this teacher's avoided windows;
    # None (no prefs or no blocks) hides the line instead of faking 100%.
    honor = services.honor_rate(names[0]) if names else None
    # Council F3: live swap status on My timetable itself — the caller's own
    # swaps (either side), including unconsented ones, exactly like the
    # requests page shows them. Read-only.
    my_swaps = []
    if names:
        my_swaps = list(ChangeRequest.objects.filter(kind="swap", teacher__in=names)
                        | ChangeRequest.objects.filter(kind="swap", counterpart_teacher__in=names))[:5]
        for swap in my_swaps:
            swap.can_consent = swap.status == "pending" and swap.counterpart_teacher in names
    return render(request, "my_timetable.html", {"can_write": _can_write(request), "version": version,
                                                "rows": rows, "grid": grid,
                                                "honor": honor,
                                                "teacher_name": names[0] if names else "",
                                                "my_swaps": my_swaps})


# --- Term schedule (/ui/schedule/): dated recurrence view ----------------------
# Read-only. The math is `scheduler/recurrence.py` (pure, DB-free); this view's
# only job is shaping ORM rows into the plain dicts the engine takes and handing
# the report to the template. Those exact shapes are what
# `scheduler/test_fall2026_fixture.py` feeds the engine in-process, so a drift
# between "what the page shows" and "what the engine computes" fails a test.

def _term_engine_inputs(term):
    """DB rows for one term -> the dict shapes `scheduler.recurrence` takes."""
    from scheduler.models import StudentEnrollment
    from scheduler.models_recurrence import MeetingException, RecurringMeeting, TermEvent

    meetings = [
        {"id": m.code, "session_id": m.session.code, "room_id": m.room.code if m.room else None,
         "days": list(m.days), "start": m.start, "end": m.end,
         "start_date": m.start_date, "end_date": m.end_date, "timezone": m.timezone}
        for m in RecurringMeeting.objects.filter(term=term).select_related("session", "room")
    ]
    exceptions = [
        {"meeting_id": x.meeting.code, "date": x.date, "kind": x.kind,
         "new_date": x.new_date, "new_day": x.new_day,
         "new_start": x.new_start, "new_end": x.new_end,
         "new_room_id": x.new_room.code if x.new_room else None,
         "reason": x.reason}
        for x in MeetingException.objects.filter(meeting__term=term).select_related("meeting", "new_room")
    ]
    events = list(TermEvent.objects.filter(term=term).select_related("room"))
    closures = [
        {"start_date": e.start_date, "end_date": e.end_date, "title": e.title}
        for e in events if e.kind == "closure"
    ]
    sessions = {
        s.code: {"teacher": s.teacher or "", "strength": s.combined_strength}
        for s in Session.objects.all()
    }
    rooms = {
        r.code: {"capacity": r.capacity, "name": r.name or r.code}
        for r in Room.objects.all()
    }
    enrollments: dict = {}
    for enr in StudentEnrollment.objects.filter(is_active=True).select_related("student", "session"):
        enrollments.setdefault(enr.student.erp_id, []).append(enr.session.code)
    term_dict = {"name": term.name, "start_date": term.start_date, "end_date": term.end_date,
                 "timezone": term.timezone}
    return term_dict, meetings, exceptions, closures, sessions, rooms, enrollments, events


def _term_selected(request):
    """(terms, selected): ?term=<code> or the first term; selected is None when none exist."""
    from scheduler.models_recurrence import Term

    terms = list(Term.objects.all())
    wanted = (request.GET.get("term") or "").strip()
    selected = next((t for t in terms if t.code == wanted), None) if wanted else None
    if selected is None and terms:
        selected = terms[0]
    return terms, selected


def _term_report(selected):
    """One term's DB rows -> (report, course_of, teacher_of, room_label, events)."""
    from scheduler.recurrence import build_report

    term_dict, meetings, exceptions, closures, sessions, rooms, enrollments, events = \
        _term_engine_inputs(selected)
    report = build_report(term_dict, meetings, exceptions, closures,
                          sessions=sessions, rooms=rooms, enrollments=enrollments)
    course_of = {s.code: s.course for s in Session.objects.all()}
    teacher_of = {s.code: (s.teacher or "") for s in Session.objects.all()}
    room_label = {code: info["name"] for code, info in rooms.items()}
    return report, course_of, teacher_of, room_label, events


def term_schedule(request):
    """GET-only: dated occurrences + conflicts for a term (?term=<code>)."""
    terms, selected = _term_selected(request)

    context = {"can_write": _can_write(request), "terms": terms, "term": selected,
               "report": None, "course_of": {}, "teacher_of": {}, "room_label": {},
               "event_rows": [], "occ_rows": [], "conflict_rows": {"room": [], "instructor": [], "student": []},
               "warning_rows": []}
    if selected is None:
        return render(request, "term_schedule.html", context)

    report, course_of, teacher_of, room_label, events = _term_report(selected)

    def _pair_rows(pairs, lead):
        rows = []
        for p in pairs:
            rows.append({
                "date": p["date"], "lead": lead(p),
                "a_course": course_of.get(p["a_session"], p["a_session"]),
                "b_course": course_of.get(p["b_session"], p["b_session"]),
                "a": f"{p['a_start']}\u2013{p['a_end']}", "b": f"{p['b_start']}\u2013{p['b_end']}",
            })
        return rows

    # M-4: a term renders one row per scheduled occurrence — weeks x meetings,
    # so the page grew with the calendar rather than with the data. Page it like
    # every other list; the heading still reports the full count.
    occurrence_rows = [
        {**occ,
         "course": course_of.get(occ["session_id"], occ["session_id"]),
         "teacher": teacher_of.get(occ["session_id"]) or "—",
         "room": room_label.get(occ["room_id"] or "", "—") if occ["room_id"] else "—",
         "weekday_name": DAY_NAMES[occ["weekday"]] if 0 <= occ["weekday"] <= 6 else "?"}
        for occ in report["occurrences"]
    ]
    context.update({
        "report": report,
        "course_of": course_of,
        "teacher_of": teacher_of,
        "room_label": room_label,
        **paginate(occurrence_rows, request, per_page=100, key="occ_rows"),
        "event_rows": events,
        "conflict_rows": {
            "room": _pair_rows(report["conflicts"]["room"],
                               lambda p: room_label.get(p["a_room"] or "", p["a_room"] or "unassigned")),
            "instructor": _pair_rows(report["conflicts"]["instructor"], lambda p: p["detail"].removeprefix("instructor ")),
            "student": _pair_rows(report["conflicts"]["student"], lambda p: p["detail"].removeprefix("student ")),
        },
        "warning_rows": [
            {"kind": w["kind"], "course": course_of.get(w["session_id"], w["session_id"]),
             "room": room_label.get(w.get("room_id") or "", ""), "detail": w["detail"]}
            for w in report["warnings"]
        ],
    })
    return render(request, "term_schedule.html", context)


def term_export_csv(request):
    """GET-only CSV download of one term's dated occurrences (?term=<code>)."""
    _, selected = _term_selected(request)
    if selected is None:
        raise Http404("no terms seeded")
    report, course_of, teacher_of, room_label, _ = _term_report(selected)
    response = HttpResponse(
        occurrence_csv(report["occurrences"],
                      course_of=course_of, teacher_of=teacher_of, room_label=room_label),
        content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="term-{selected.code}.csv"'
    return response


def term_export_ics(request):
    """GET-only ICS download: one dated VEVENT per occurrence (?term=<code>)."""
    _, selected = _term_selected(request)
    if selected is None:
        raise Http404("no terms seeded")
    report, course_of, teacher_of, room_label, _ = _term_report(selected)
    response = HttpResponse(
        occurrence_ics(report["occurrences"], term_code=selected.code, term_name=selected.name,
                       course_of=course_of, teacher_of=teacher_of, room_label=room_label),
        content_type="text/calendar; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="term-{selected.code}.ics"'
    return response


# --- S8: term editor — create/update terms; add/delete meetings, exceptions, events --


def _back_to_editor(term_code):
    """Redirect to one term's editor (or the picker when the code is unknown)."""
    code = (term_code or "").strip()
    if code:
        return redirect("ui:term_editor_term", code=code)
    return redirect("ui:term_editor")


def term_editor(request, code=None):
    """The term editor page: one term's meetings, exceptions and events, editable."""
    from scheduler.models_recurrence import MeetingException, RecurringMeeting, Term, TermEvent

    terms = list(Term.objects.all())
    selected = next((t for t in terms if t.code == code), None) if code else None
    if code and selected is None:
        raise Http404("term not found")
    if selected is None and terms:
        selected = terms[0]
    context = {
        "can_write": _can_write(request),
        "terms": terms,
        "term": selected,
        "rooms": Room.objects.order_by("code"),
        "day_choices": list(enumerate(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))),
        "meetings": [],
        "exceptions": [],
        "events": [],
    }
    if selected is not None:
        context["meetings"] = (RecurringMeeting.objects.filter(term=selected)
                               .select_related("session", "room"))
        context["exceptions"] = (MeetingException.objects.filter(meeting__term=selected)
                                 .select_related("meeting", "new_room"))
        context["events"] = TermEvent.objects.filter(term=selected).select_related("room")
    return render(request, "term_editor.html", context)


@require_write_role(refusal="html")  # a term rename moves every dated occurrence
def term_editor_save(request):
    """POST: create a term (no pk) or update one (pk)."""
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST"])
    pk = (request.POST.get("pk") or "").strip()
    fields = {
        "name": request.POST.get("name", ""),
        "start_date": request.POST.get("start_date", ""),
        "end_date": request.POST.get("end_date", ""),
        "timezone": request.POST.get("timezone", ""),
        "notes": request.POST.get("notes", ""),
    }
    try:
        if pk.isdigit():
            term = services.update_term(int(pk), **fields)
            saved = f"Term updated — {term.name}."
        else:
            term = services.create_term(code=request.POST.get("code", ""), **fields)
            saved = f"Term created — {term.name}."
    except services.DomainError as exc:
        for error in exc.errors:
            messages.error(request, f"Term not saved — {error}")
        return redirect("ui:term_editor")
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    messages.success(request, saved)
    return redirect("ui:term_editor_term", code=term.code)


@require_write_role(refusal="html")  # view-level gate, not only the middleware
def meeting_add(request):
    """POST: add one weekly meeting pattern to a term."""
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST"])
    term_code = request.POST.get("term_code", "")
    days = [d for d in request.POST.getlist("days") if str(d).strip()]
    try:
        meeting = services.create_meeting(
            term_code=term_code,
            session_code=request.POST.get("session_code", ""),
            room_code=request.POST.get("room_code", ""),
            days=days,
            start=request.POST.get("start", ""),
            end=request.POST.get("end", ""),
            start_date=request.POST.get("start_date", ""),
            end_date=request.POST.get("end_date", ""),
        )
    except services.DomainError as exc:
        for error in exc.errors:
            messages.error(request, f"Meeting not added — {error}")
        return _back_to_editor(term_code)
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    messages.success(request, f"Meeting added — {meeting.code}.")
    return _back_to_editor(meeting.term.code)


@require_write_role(refusal="html")  # an edit moves every dated occurrence of the meeting
def meeting_update(request, pk: int):
    """POST: edit one meeting's room, days, times and date range in place."""
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST"])
    from scheduler.models_recurrence import RecurringMeeting

    term_code = get_object_or_404(RecurringMeeting.objects.select_related("term"), pk=pk).term.code
    try:
        meeting = services.update_meeting(
            pk, room_code=request.POST.get("room_code", ""),
            days=[d for d in request.POST.getlist("days") if str(d).strip()],
            start=request.POST.get("start", ""), end=request.POST.get("end", ""),
            start_date=request.POST.get("start_date", ""), end_date=request.POST.get("end_date", ""))
    except services.DomainError as exc:
        for error in exc.errors:
            messages.error(request, f"Meeting not saved — {error}")
        return _back_to_editor(term_code)
    messages.success(request, f"Meeting saved — {meeting.code}.")
    return _back_to_editor(term_code)


@require_write_role(refusal="html")  # view-level gate, not only the middleware
def meeting_delete(request, pk: int):
    """POST/DELETE: remove a meeting pattern (its exceptions cascade)."""
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    from scheduler.models_recurrence import RecurringMeeting

    meeting = get_object_or_404(RecurringMeeting.objects.select_related("term"), pk=pk)
    term_code = meeting.term.code
    try:
        note = services.delete_meeting(pk)
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    messages.success(request, f"Meeting deleted — {note}.")
    return _back_to_editor(term_code)


@require_write_role(refusal="html")  # view-level gate, not only the middleware
def exception_add(request):
    """POST: cancel or move one dated occurrence of a meeting."""
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST"])
    meeting_code = request.POST.get("meeting_code", "")
    try:
        row = services.create_exception(
            meeting_code=meeting_code,
            date=request.POST.get("date", ""),
            kind=request.POST.get("kind", ""),
            new_date=request.POST.get("new_date", ""),
            new_day=request.POST.get("new_day", ""),
            new_start=request.POST.get("new_start", ""),
            new_end=request.POST.get("new_end", ""),
            new_room_code=request.POST.get("new_room_code", ""),
            reason=request.POST.get("reason", ""),
        )
    except services.DomainError as exc:
        for error in exc.errors:
            messages.error(request, f"Exception not added — {error}")
        from scheduler.models_recurrence import RecurringMeeting

        meeting = (RecurringMeeting.objects.filter(code=meeting_code.strip())
                   .select_related("term").first())
        return _back_to_editor(meeting.term.code if meeting else "")
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    messages.success(request, f"Exception added — {row.meeting.code} {row.date} {row.kind}.")
    return _back_to_editor(row.meeting.term.code)


@require_write_role(refusal="html")  # view-level gate, not only the middleware
def exception_delete(request, pk: int):
    """POST/DELETE: remove one exception (the occurrence returns to its pattern)."""
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    from scheduler.models_recurrence import MeetingException

    row = get_object_or_404(MeetingException.objects.select_related("meeting__term"), pk=pk)
    term_code = row.meeting.term.code
    try:
        note = services.delete_exception(pk)
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    messages.success(request, f"Exception deleted — {note}.")
    return _back_to_editor(term_code)


@require_write_role(refusal="html")  # view-level gate, not only the middleware
def event_add(request):
    """POST: add one term event (one-time event or all-day closure)."""
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST"])
    term_code = request.POST.get("term_code", "")
    try:
        event = services.create_event(
            term_code=term_code,
            title=request.POST.get("title", ""),
            kind=request.POST.get("kind", ""),
            start_date=request.POST.get("start_date", ""),
            end_date=request.POST.get("end_date", ""),
            location=request.POST.get("location", ""),
            room_code=request.POST.get("room_code", ""),
            start=request.POST.get("start", ""),
            end=request.POST.get("end", ""),
            reason=request.POST.get("reason", ""),
        )
    except services.DomainError as exc:
        for error in exc.errors:
            messages.error(request, f"Event not added — {error}")
        return _back_to_editor(term_code)
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    messages.success(request, f"Event added — {event.title}.")
    return _back_to_editor(event.term.code)


@require_write_role(refusal="html")  # view-level gate, not only the middleware
def event_delete(request, pk: int):
    """POST/DELETE: remove one term event."""
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    from scheduler.models_recurrence import TermEvent

    event = get_object_or_404(TermEvent.objects.select_related("term"), pk=pk)
    term_code = event.term.code
    try:
        note = services.delete_event(pk)
    except services.NotFound as exc:
        raise Http404(str(exc)) from None
    messages.success(request, f"Event deleted — {note}.")
    return _back_to_editor(term_code)


def _only_teacher(rows: list, teacher) -> list:
    """Per-teacher slice of published rows (?teacher=); empty teacher = whole term."""
    if not (teacher or "").strip():
        return rows
    owners = {s.code: (s.teacher or "") for s in Session.objects.all()}
    return [row for row in rows if owners.get(row.get("session_id", row.get("session", ""))) == teacher.strip()]


def _only_room(rows: list, room) -> list:
    """4.6 room-centric slice of published rows (?room=); empty room = whole term."""
    if not (room or "").strip():
        return rows
    return [row for row in rows if row.get("room_id", "") == room.strip()]


# --- P40: first-run setup wizard (/setup/), token-gated since fix #39 ---------
# This used to mint a superuser for ANY anonymous visitor while no superuser
# existed, so on a fresh deployment whoever reached /setup/ first owned the
# installation — a race with an unauthenticated attacker in it. It now needs a
# one-time token that only `manage.py createsuperuser_token` can produce: it lives
# in one terminal, expires in 15 minutes and is spent on first use, atomically, so
# there is no window in which two callers both win.
#
# The security.py exemption stays exactly as it is — the wizard is reachable
# pre-login only while no superuser exists, which is precisely the window in which
# the token has to be postable. Without it, an enforced deployment (SCHED_REQUIRE_LOGIN
# / DEBUG=0) could never finish its own first run.

INSECURE_SCAFFOLD_PREFIX = "django-insecure-"  # Django's startproject marker; never a real key

SETUP_TOKEN_HELP = ("Run `python manage.py createsuperuser_token` on this server and paste "
                    "the token it prints. One-time, valid 15 minutes.")


class SetupForm(UserCreationForm):
    """UserCreationForm plus the one-time setup token.

    The token is a FIELD, not a context variable: `setup.html` renders
    `{{ form.as_p }}`, so the wizard gains a token box with no template change, and
    a wrong or expired token re-renders as an ordinary field error on the same 200
    this POST has always answered with. A missing admin is therefore a form error
    like every other bad field on this project, not a second refusal shape to drift
    from `_forbidden_response`, and no status code on this route moves.
    """

    setup_token = forms.CharField(
        label="Setup token",
        help_text=SETUP_TOKEN_HELP,
        widget=forms.TextInput(attrs={"autocomplete": "off"}),
    )


def _secret_posture() -> list:
    """Read-only secret posture: booleans + counts only, key VALUE never in context."""
    key = dj_settings.SECRET_KEY or ""
    from_env = bool(os.environ.get("DJANGO_SECRET_KEY"))
    return [
        {"label": "DEBUG mode", "ok": not dj_settings.DEBUG, "detail":
         "off (production)" if not dj_settings.DEBUG else "on (development — switch off for pilot)"},
        {"label": "Secret key source", "ok": from_env and not key.startswith(INSECURE_SCAFFOLD_PREFIX), "detail":
         "environment variable" if from_env else "insecure scaffold default — set DJANGO_SECRET_KEY"},
        {"label": "Secret key strength", "ok": len(key) >= 32, "detail":
         f"{len(key)} chars (value never shown)"},
        {"label": "Allowed hosts", "ok": bool(dj_settings.ALLOWED_HOSTS), "detail":
         ", ".join(dj_settings.ALLOWED_HOSTS) or "empty — set DJANGO_ALLOWED_HOSTS"},
    ]


def setup_wizard(request):
    """First-run wizard, one page + plain POST; only while no superuser exists
    (GET redirects to login once set up).

    Creating the admin additionally requires the one-time token (fix #39). The form
    is validated first so a mistyped password does not burn the operator's token;
    the token is then spent atomically by the service before the insert.
    """
    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(["GET", "POST"])
    if User.objects.filter(is_superuser=True).exists():
        if request.method == "GET":
            return redirect("login")
        return render(request, "setup.html", {"posture": _secret_posture(), "already_setup": True})
    if request.method == "POST":
        form = SetupForm(request.POST)
        if form.is_valid():
            try:
                admin = services.create_first_superuser(
                    username=form.cleaned_data["username"],
                    password=form.cleaned_data["password1"],
                    token=form.cleaned_data["setup_token"],
                )
            except (services.SetupTokenInvalid, services.DomainError) as exc:
                # No admin, no token spent twice, same 200 the form always answered.
                form.add_error("setup_token", str(exc))
            else:
                return render(request, "setup.html", {"posture": _secret_posture(), "created": admin.username})
        return render(request, "setup.html", {"posture": _secret_posture(), "form": form})
    # ?token= pre-fills the box for an operator following a printed link; the access
    # log records request.path, not the query string, so the token is not logged.
    return render(request, "setup.html", {
        "posture": _secret_posture(),
        "form": SetupForm(initial={"setup_token": (request.GET.get("token") or "").strip()}),
    })


# --- P46: notification preferences (/ui/notifications/) ----------------------

def notifications_page(request):
    """The notification console: master switches (read-only), the per-user
    channel × event matrix (2.2), own email edit + test send, and the link to
    the in-app inbox (2.1)."""
    if request.method == "POST":
        if not getattr(request.user, "is_authenticated", False):
            return redirect("login")
        if request.POST.get("action") == "test":
            to = (request.user.email or "").strip()
            if not to:
                messages.error(request, "Set your email first — nothing to send to.")
            else:
                try:
                    notify_publish("test-notifications", to)
                except Exception as exc:  # fail-loud send, never a 500
                    messages.error(request, f"Test email failed: {exc}")
                    audit("notify_failed", "test", to, str(exc)[:200])
                else:
                    messages.success(request, f"Test email sent to {to}.")
                    audit("notify_test", "User", request.user.pk, to)
        elif request.POST.get("action") == "prefs":
            # The matrix posts one checkbox pair per event type; an absent
            # checkbox means OFF — submitting the form is how a user opts out.
            saved = 0
            for event_type, _label in NOTIFY_EVENTS:
                NotificationPreference.objects.update_or_create(
                    user=request.user, event_type=event_type,
                    defaults={"inapp": f"inapp_{event_type}" in request.POST,
                              "email": f"email_{event_type}" in request.POST},
                )
                saved += 1
            audit("notify_prefs", "User", request.user.pk, f"{saved} event type(s) pinned")
            messages.success(request, "Notification preferences saved.")
        else:
            services.set_notification_email(request.user, request.POST.get("email"))
            messages.success(request, "Notification email saved.")
        return redirect("ui:notifications")
    email = ""
    matrix = []
    if getattr(request.user, "is_authenticated", False):
        email = getattr(request.user, "email", "") or ""
        prefs = {pref.event_type: pref
                 for pref in NotificationPreference.objects.filter(user=request.user)}
        for event_type, label in NOTIFY_EVENTS:
            pref = prefs.get(event_type)
            matrix.append({
                "event_type": event_type, "label": label,
                "inapp": pref.inapp if pref is not None else True,
                "email": pref.email if pref is not None else True,
            })
    return render(request, "notifications.html", {
        "can_write": _can_write(request),
        "toggles": [(name, label, _notify_on(name)) for name, label in NOTIFY_TOGGLES],
        "matrix": matrix,
        "email": email, "smtp_configured": _smtp_configured(),
    })


# --- Settings hub, profile, and account administration ------------------------
# One in-app surface for the things an admin otherwise had to find in Django
# admin, plus a self-service profile and password path. Every mutation delegates
# to services; this module only parses, gates, and renders.

def _backup_status() -> dict:
    """Read-only view of `backups/LAST_BACKUP.txt` (never runs a backup)."""
    from datetime import datetime, timezone as dt_timezone
    from pathlib import Path

    base = Path(dj_settings.BASE_DIR) / "backups"
    manifest = base / "LAST_BACKUP.txt"
    status = {
        "manifest": manifest.exists(), "last": None, "age_days": None, "stale": True,
        "files": 0, "total_bytes": 0, "integrity": "", "off_box": "", "remote_unset": False,
    }
    try:
        if base.is_dir():
            files = [row for row in base.iterdir() if row.is_file()]
            status["files"] = len(files)
            status["total_bytes"] = sum(row.stat().st_size for row in files)
        if manifest.exists():
            status["last"] = datetime.fromtimestamp(manifest.stat().st_mtime, tz=dt_timezone.utc)
            age_seconds = (timezone.now() - status["last"]).total_seconds()
            status["age_days"] = max(0, int(age_seconds // 86400))
            status["stale"] = age_seconds > 7 * 86400
            for line in manifest.read_text(encoding="utf-8", errors="replace").splitlines():
                key, _, value = line.partition(":")
                key, value = key.strip(), value.strip()
                if key == "integrity":
                    status["integrity"] = value
                elif key == "off_box_copy":
                    status["off_box"] = value
                    status["remote_unset"] = "BACKUP_REMOTE is unset" in value
    except OSError:
        return status
    return status


def system_health(request):
    """Admin-only, read-only health snapshot: db, migrations, backups,
    webhook delivery, assistant budget and conversation counts."""
    if not request.user.is_authenticated:
        return redirect("login")
    if role_of(request.user) != "admin":
        return _forbidden_response(request)
    from scheduler import health_report
    return render(request, "settings_health.html",
                  {"health": health_report.collect(), "can_write": True})


def push_subscribe(request):
    """C2 — register a browser push subscription (login required; JSON POST).

    The endpoint is unique per browser: a re-subscribe replaces its keys
    instead of stacking. Fails closed on malformed payloads."""
    if not getattr(request.user, "is_authenticated", False):
        return JsonResponse({"ok": False, "error": "login required"}, status=403)
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "POST only"}, status=405)
    try:
        payload = json.loads(request.body or b"{}")
        endpoint = str(payload.get("endpoint") or "").strip()
        keys = payload.get("keys") or {}
        p256dh = str(keys.get("p256dh") or "").strip()
        auth = str(keys.get("auth") or "").strip()
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "bad JSON"}, status=400)
    if not endpoint.startswith("https://") or not p256dh or not auth:
        return JsonResponse({"ok": False, "error": "endpoint/keys required (https endpoint)"}, status=400)
    from scheduler.models_notify import PushSubscription
    subscription, created = PushSubscription.objects.update_or_create(
        endpoint=endpoint,
        defaults={"user": request.user, "p256dh": p256dh[:128], "auth": auth[:64]})
    audit("push_subscribe", "PushSubscription", subscription.pk,
          "created" if created else "renewed")
    return JsonResponse({"ok": True, "created": created})


def push_unsubscribe(request):
    """C2 — drop one push subscription (login required; the owner's only)."""
    if not getattr(request.user, "is_authenticated", False):
        return JsonResponse({"ok": False, "error": "login required"}, status=403)
    if request.method != "POST":
        return JsonResponse({"ok": False, "error": "POST only"}, status=405)
    try:
        payload = json.loads(request.body or b"{}")
        endpoint = str(payload.get("endpoint") or "").strip()
    except json.JSONDecodeError:
        return JsonResponse({"ok": False, "error": "bad JSON"}, status=400)
    from scheduler.models_notify import PushSubscription
    deleted, _ = PushSubscription.objects.filter(endpoint=endpoint, user=request.user).delete()
    if deleted:
        audit("push_unsubscribe", "PushSubscription", endpoint[:200], "")
    return JsonResponse({"ok": True, "deleted": bool(deleted)})


def push_status(request):
    """C2 — whether this server can actually deliver pushes (keys + lib)."""
    return JsonResponse({
        "vapid_ready": services._vapid_ready(),
        "pywebpush": services._webpush_fn() is not None,
        "subscriptions": (request.user.push_subscriptions.count()
                          if getattr(request.user, "is_authenticated", False) else 0),
    })



def settings_hub(request):
    """The workspace settings overview.

    Read access needs a login (a teacher still owns their profile and password);
    the admin-only cards are omitted for non-admins rather than shown disabled.
    """
    if not getattr(request.user, "is_authenticated", False):
        return redirect("login")
    from scheduler import flags, health
    from scheduler.models_audit import AuditLog
    from scheduler.models_identity import StudentIdentityLink
    from scheduler.models_llm import LLMCredential
    from scheduler.models_notify import WebhookEndpoint
    from scheduler.models_token import ApiToken

    role = role_of(request.user)
    is_admin = role == "admin"
    profile = AppUser.objects.filter(user=request.user).first()
    credentials = LLMCredential.objects.filter(user=request.user)
    default_credential = (credentials.filter(is_default=True).first()
                          or credentials.order_by("pk").first())
    prefs = NotificationPreference.objects.filter(user=request.user)

    published = None
    version_counts = {"published": 0, "draft": 0, "archived": 0}
    if is_admin:
        scope = _department_scope(request.user)
        versions = TimetableVersion.objects.all()
        if scope is not None:
            versions = versions.filter(department=scope) if scope else versions.none()
        for state, count in versions.order_by().values_list("state").annotate(total=Count("id")):
            version_counts[state] = count
        published = versions.filter(state="published").order_by("-id").first()

    counts = {}
    if is_admin:
        counts = {
            "accounts": User.objects.count(),
            "student_links": StudentIdentityLink.objects.filter(status="pending").count(),
            "webhooks": WebhookEndpoint.objects.filter(active=True).count(),
            "api_tokens": ApiToken.objects.filter(revoked_at__isnull=True).count(),
            "audit_rows": AuditLog.objects.count(),
        }
    system = {
        "commit": health.COMMIT,
        "debug": bool(dj_settings.DEBUG),
        "database": dj_settings.DATABASES["default"]["ENGINE"].rsplit(".", 1)[-1],
        "login_required": bool(getattr(dj_settings, "SCHED_REQUIRE_LOGIN", False)),
        "read_only": bool(getattr(dj_settings, "SCHED_READ_ONLY", False)),
        "smtp": _smtp_configured(),
        "email_host": getattr(dj_settings, "EMAIL_HOST", "") or "not configured",
    }
    return render(request, "settings.html", {
        "can_write": _can_write(request),
        "is_admin": is_admin,
        "is_superuser": bool(request.user.is_superuser),
        "profile": profile,
        "profile_name": (profile.name if profile else request.user.username),
        "department": (profile.department if profile else ""),
        "credentials": credentials.order_by("-is_default", "label"),
        "credential_count": credentials.count(),
        "default_credential": default_credential,
        "prefs_count": prefs.count(),
        "event_types": len(NOTIFY_EVENTS),
        # C2: push posture for the settings card — honest, not aspirational.
        "push_ready": services._vapid_ready() and services._webpush_fn() is not None,
        "push_state": ("VAPID keys are set but pywebpush is not installed"
                       if services._vapid_ready() else
                       "has no VAPID keys configured (SCHED_VAPID_* env)"),
        "push_subscriptions": (request.user.push_subscriptions.count()
                               if getattr(request.user, "is_authenticated", False) else 0),
        "push_vapid_key_json": (getattr(dj_settings, "SCHED_VAPID_PUBLIC_KEY", "") or ""
                                if services._vapid_ready() else ""),
        "pending_links": (StudentIdentityLink.objects.filter(status="pending").count()
                          if is_admin else 0),
        "counts": counts,
        "published": published,
        "version_counts": version_counts,
        "flags": flags.list_flags() if is_admin else {},
        "system": system,
        "smtp_configured": _smtp_configured(),
        "backup": _backup_status() if is_admin else None,
        "retention": (services.conversation_retention(
            getattr(dj_settings, "SCHED_CONVERSATION_RETENTION_DAYS", 0))
            if is_admin else None),
    })


def settings_profile(request):
    """Self-service display name + notification email (POST only)."""
    if not getattr(request.user, "is_authenticated", False):
        return redirect("login")
    if request.method not in ("POST",):
        # 405 stays 405 (test_settings_hub pins the method contract: a GET must
        # not reach the mutation). The improvement is the BODY — a bare empty
        # 405 is indistinguishable from a crash, so it now renders the shell
        # with a route home.
        return render(request, "method_not_allowed.html", {
            "endpoint": "Profile update", "allowed": ["POST"], "back": "/settings/",
        }, status=405)
    try:
        services.update_own_profile(
            request.user,
            name=request.POST.get("name", ""),
            email=request.POST.get("email", ""),
        )
    except services.DomainError as exc:
        for error in exc.errors:
            messages.error(request, error)
    else:
        messages.success(request, "Profile saved.")
    return redirect("ui:settings")


def settings_people(request):
    """Admin roster: accounts, effective role, department, and active state.

    A non-superuser admin sees only their own department and gets a read-only
    view; only a superuser may change a role (privilege escalation) or
    deactivate an account.
    """
    if not getattr(request.user, "is_authenticated", False):
        return redirect("login")
    if role_of(request.user) != "admin":
        return _forbidden_response(request)
    scope = _department_scope(request.user)
    query = (request.GET.get("q") or "").strip()
    accounts = (User.objects.select_related("app_profile").prefetch_related("groups")
                .order_by("username"))
    if scope is not None:
        accounts = (accounts.filter(app_profile__department=scope) if scope
                    else accounts.none())
    if query:
        accounts = accounts.filter(Q(username__icontains=query)
                                   | Q(app_profile__name__icontains=query))
    can_manage = bool(request.user.is_superuser)
    rows = []
    for account in accounts[:300]:
        profile = getattr(account, "app_profile", None)
        rows.append({
            "id": account.pk,
            "username": account.username,
            "name": profile.name if profile else account.username,
            "role": role_of(account),
            "department": profile.department if profile else "",
            "is_active": account.is_active,
            "is_superuser": account.is_superuser,
            "last_login": account.last_login,
            "editable": (can_manage and account.pk != request.user.pk
                         and not account.is_superuser),
        })
    return render(request, "settings_people.html", {
        "can_write": _can_write(request),
        "can_manage": can_manage,
        "rows": rows,
        "query": query,
        "role_options": services.PERSON_ROLES,
        "departments": sorted(services.known_department_codes()),
        "total": len(rows),
    })


def settings_person_update(request, pk: int):
    """Superuser-only account update (role, department, name, active)."""
    if not getattr(request.user, "is_authenticated", False):
        return redirect("login")
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    try:
        services.update_person(
            request.user, pk,
            name=request.POST.get("name", ""),
            department=request.POST.get("department", ""),
            role=request.POST.get("role", ""),
            is_active=bool(request.POST.get("is_active")),
        )
    except services.DomainError as exc:
        for error in exc.errors:
            messages.error(request, error)
    else:
        messages.success(request, "Account updated.")
    return redirect("ui:settings_people")


def settings_person_create(request):
    """Superuser-only account creation (no email dependency; password set once)."""
    if not getattr(request.user, "is_authenticated", False):
        return redirect("login")
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    try:
        account = services.create_account(
            request.user,
            username=request.POST.get("username", ""),
            name=request.POST.get("name", ""),
            email=request.POST.get("email", ""),
            department=request.POST.get("department", ""),
            role=request.POST.get("role", "teacher"),
            password=request.POST.get("password", ""),
        )
    except services.DomainError as exc:
        for error in exc.errors:
            messages.error(request, error)
    else:
        messages.success(request, f"Account {account.username!r} created.")
    return redirect("ui:settings_people")


def settings_webhooks(request):
    """Webhook subscriber registry: list, create/update, delete (superuser writes)."""
    if not getattr(request.user, "is_authenticated", False):
        return redirect("login")
    if role_of(request.user) != "admin":
        return _forbidden_response(request)
    from scheduler.models_notify import WebhookEndpoint

    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "delete":
                services.delete_webhook_endpoint(request.user, int(request.POST.get("pk", "")))
                messages.success(request, "Webhook endpoint deleted.")
                return redirect("ui:settings_webhooks")
            if action == "replay":
                delivery = services.replay_webhook_delivery(
                    request.user, request.POST.get("delivery_id"))
                messages.success(
                    request,
                    f"Replayed delivery {delivery.delivery_id} — "
                    f"{'delivered' if delivery.ok else 'failed'} "
                    f"(attempt {delivery.attempts}).")
                return redirect("ui:settings_webhooks")
            pk = request.POST.get("pk") or None
            services.save_webhook_endpoint(
                request.user,
                pk=int(pk) if pk else None,
                label=request.POST.get("label", ""),
                url=request.POST.get("url", ""),
                secret=request.POST.get("secret", ""),
                active=bool(request.POST.get("active")),
            )
            messages.success(request, "Webhook endpoint saved.")
        except services.DomainError as exc:
            for error in exc.errors:
                messages.error(request, error)
        except (TypeError, ValueError):
            messages.error(request, "Choose a valid webhook endpoint.")
        return redirect("ui:settings_webhooks")

    rows = [{
        "id": row.pk, "label": row.label, "url": row.url, "active": row.active,
        "created": row.created_at, "has_secret": bool(row._secret_encrypted),
    } for row in WebhookEndpoint.objects.order_by("id")]

    from scheduler.models_publish import WebhookDelivery

    deliveries = []
    for row in (WebhookDelivery.objects.select_related("event", "event__version")
                .order_by("-created_at")[:50]):
        deliveries.append({
            "id": row.pk,
            "event_id": row.event.event_id,
            "version": row.event.version_id,
            "url": row.url,
            "ok": row.ok,
            "status_code": row.status_code,
            "attempts": row.attempts,
            "last_error": row.last_error,
            "next_attempt_at": row.next_attempt_at,
            "created": row.created_at,
            "delivered_at": row.delivered_at,
        })
    return render(request, "settings_webhooks.html", {
        "can_write": _can_write(request),
        "can_manage": bool(request.user.is_superuser),
        "rows": rows,
        "deliveries": deliveries,
    })


def settings_tokens(request):
    """API token registry: list, mint (shown once), revoke. Superuser writes."""
    if not getattr(request.user, "is_authenticated", False):
        return redirect("login")
    if role_of(request.user) != "admin":
        return _forbidden_response(request)
    from scheduler.models_token import ALL_SCOPES, ApiToken

    new_token = None
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "mint":
            scopes = [name for name in request.POST.getlist("scopes") if name]
            raw_days = (request.POST.get("expires_days") or "").strip()
            try:
                expires_days = int(raw_days) if raw_days else 0
            except ValueError:
                messages.error(request, "Expiry must be a whole number of days.")
                return redirect("ui:settings_tokens")
            try:
                row, new_token = services.mint_api_token(
                    request.user, label=request.POST.get("label", ""),
                    scopes=scopes, expires_days=expires_days)
                messages.success(request, f"Token {row.label!r} created. Copy it now — it is not shown again.")
            except services.DomainError as exc:
                for error in exc.errors:
                    messages.error(request, error)
        elif action == "revoke":
            try:
                row = services.revoke_api_token(request.user, int(request.POST.get("pk", "")))
                messages.success(request, f"Token {row.label!r} revoked.")
            except services.DomainError as exc:
                for error in exc.errors:
                    messages.error(request, error)
            except (TypeError, ValueError):
                messages.error(request, "Choose a token to revoke.")
            return redirect("ui:settings_tokens")
        else:
            messages.error(request, "Unknown action.")
            return redirect("ui:settings_tokens")
    rows = [{
        "id": row.pk, "label": row.label, "scopes": row.scopes,
        "created": row.created_at, "last_used": row.last_used_at,
        "expires": row.expires_at, "revoked": row.revoked_at,
        "valid": row.is_valid(),
    } for row in ApiToken.objects.all()[:200]]
    return render(request, "settings_tokens.html", {
        "can_write": _can_write(request),
        "can_manage": bool(request.user.is_superuser),
        "rows": rows,
        "scopes": ALL_SCOPES,
        "new_token": new_token,
    })


def settings_feeds(request):
    """Feed-link registry: cut off a leaked `/my/ics/`, `/room/ics/` or `/widget/` link.

    Same posture as `/settings/tokens/` — these are credentials, so the page is
    admin-gated and a cutoff is audited. What an operator brings here is the thing that
    leaked: a browser-bar URL or the token inside it. `services.revoke_feed_link`
    recognises both and stores only the sha256 (`models_feed`), so this page can never
    re-issue a live link from its own history.
    """
    if not getattr(request.user, "is_authenticated", False):
        return redirect("login")
    if role_of(request.user) != "admin":
        return _forbidden_response(request)
    from scheduler.models_feed import FeedRevocation

    if request.method == "POST":
        if request.POST.get("action") == "revoke":
            try:
                row = services.revoke_feed_link(
                    request.user, request.POST.get("token", ""),
                    reason=request.POST.get("reason", ""))
                messages.success(request,
                                 f"Feed link for {row.kind} {row.subject!r} is cut off.")
            except services.DomainError as exc:
                for error in exc.errors:
                    messages.error(request, error)
            return redirect("ui:settings_feeds")
        messages.error(request, "Unknown action.")
        return redirect("ui:settings_feeds")
    rows = list(FeedRevocation.objects.order_by("-created_at")[:50])
    return render(request, "settings_feeds.html", {"rows": rows})


# --- Phase 2 (2.1): the in-app inbox -----------------------------------------

def inbox(request):
    """The caller's notifications, newest first, with mark-read actions.

    An anonymous caller is sent to login even if SCHED_REQUIRE_LOGIN is off:
    the inbox is per-user by definition, and an empty anonymous inbox would
    look like "you have no notifications" — a lie about someone else's data.
    """
    if not getattr(request.user, "is_authenticated", False):
        return redirect("login")
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "read":
            try:
                notification_id = int(request.POST.get("id", ""))
            except (TypeError, ValueError):
                return HttpResponseBadRequest("Invalid notification ID")
            if not 0 < notification_id < 2**63:
                return HttpResponseBadRequest("Invalid notification ID")
            Notification.objects.filter(user=request.user,
                                        pk=notification_id).update(read_at=timezone.now())
        elif action == "read_all":
            Notification.objects.filter(user=request.user, read_at__isnull=True) \
                .update(read_at=timezone.now())
        if request.headers.get("HX-Request"):
            return _inbox_fragment(request)
        return redirect("ui:inbox")
    return _inbox_fragment(request)


def _inbox_fragment(request):
    rows = list(Notification.objects.filter(user=request.user)
                .order_by("-created_at")[:100])
    return render(request, "inbox.html", {
        "rows": rows,
        "unread": sum(1 for row in rows if row.read_at is None),
        "can_write": _can_write(request),
    })


# --- Phase 2 (2.4): the request thread ----------------------------------------

def request_thread(request, pk: int):
    """One request's negotiation trail: summary, comments, decision log.

    Read gate is `visible_change_request` — the same predicate as the queue,
    so a thread is visible exactly when its row is. POST appends a comment;
    any viewer of the request may speak (teachers on their own request, HODs
    and admins while deciding it).
    """
    change = services.visible_change_request(getattr(request, "user", None), pk)
    if change is None:
        return _hidden_change_request(request, pk)
    if request.method == "POST":
        body = (request.POST.get("comment") or "").strip()
        if body:
            services.add_change_request_comment(request.user, change, body)
            messages.success(request, "Comment added to the thread.")
        else:
            messages.error(request, "Comment is empty — nothing added.")
        return redirect("ui:request_thread", pk)
    comments = list(change.comments.order_by("created_at"))
    return render(request, "request_thread.html", {
        "change": change,
        "comments": comments,
        "day_name": services.day_name(change.proposed_day),
        "can_write": _can_write(request),
    })


# --- BYOK: bring your own key (/llm-keys/) ----------------------------------
# Fix #34: the only guard here was `is_authenticated`, so any logged-in teacher
# could store a credential, make the server issue outbound calls to that endpoint
# and read the reply back — a spend/egress/SSRF surface. BYOK is an Admin/HR
# console like every other write control in this file, so it takes the same
# WRITE_ROLES gate the rest of the module uses (`_can_write` reads the same
# WRITE_ROLES from security.py that SecurityMiddleware enforces).
#
# Fix #33 (the entry-point `base_url` check), fix #43 (the key is encrypted at
# rest, so the write goes through `set_api_key()`) and the whole write itself now
# live in `scheduler/services.py::create_llm_credential`. What stays here is the
# console: the role gate, the two flashes and the outbound test/ask paths, all of
# which need a request.


def llm_keys(request):
    from scheduler.models_llm import LLMCredential
    if not getattr(request.user, "is_authenticated", False):
        return redirect("login")
    if not _can_write(request):
        return _forbidden_response(request)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add":
            label = request.POST.get("label", "").strip()
            model = request.POST.get("model", "").strip()
            api_key = request.POST.get("api_key", "").strip()
            try:
                services.create_llm_credential(
                    user=request.user,
                    label=label,
                    model=model,
                    api_key=api_key,
                    provider=request.POST.get("provider", "openai"),
                    base_url=request.POST.get("base_url", ""),
                    is_default=bool(request.POST.get("is_default")),
                )
            except services.DomainError as exc:
                for error in exc.errors:
                    messages.error(request, error)
            else:
                messages.success(request, f"Key {label!r} saved.")
            return redirect("ui:llm_keys")
        if action == "delete":
            services.delete_llm_credential(request.user, request.POST.get("pk"))
            messages.success(request, "Key deleted.")
            return redirect("ui:llm_keys")
        if action == "test":
            cred = LLMCredential.objects.filter(user=request.user, pk=request.POST.get("pk")).first()
            if cred is None:
                messages.error(request, "No such key.")
            else:
                from ai import providers
                try:
                    key = services.decrypt_llm_key(cred)  # the stored column is an envelope
                    out = providers.ping(providers.ProviderConfig(cred.provider, cred.model, key, cred.base_url))
                    messages.success(request, f"OK — {cred.model} replied: {out[:60]!r}")
                except (services.DomainError, providers.ProviderError) as e:
                    messages.error(request, f"Test failed: {e}")
            return redirect("ui:llm_keys")
        if action == "ask":
            from ai import providers
            from scheduler import chat_service

            try:
                credential = chat_service.resolve_credential(request.user)
                question = chat_service.validate_question(request.POST.get("question", ""))
                chat_service.claim_send(request.user)
                chat_service.acquire_busy(request.user)
                try:
                    _, answer = chat_service.ask(
                        request.user, question, credential,
                        reasoning=bool(request.POST.get("reasoning")),
                        complete_fn=providers.complete, persist=False,
                    )
                finally:
                    chat_service.release_busy(request.user)
            except chat_service.ChatError as exc:
                messages.error(request, str(exc))
            else:
                return render(request, "llm_keys.html",
                              _llm_ctx(request, answer=answer, asked=question))
            return redirect("ui:llm_keys")
    return render(request, "llm_keys.html", _llm_ctx(request))


def _llm_ctx(request, **extra):
    from scheduler.models_llm import LLMCredential, PROVIDERS
    return {
        "keys": LLMCredential.objects.filter(user=request.user).order_by("-is_default", "label"),
        "providers": PROVIDERS,
        "can_write": _can_write(request),
        **extra,
    }


# --- Phase 3 scheduling power tools -------------------------------------------
# 3.1 skills matrix, 3.2 substitute picks on the repair form, 3.3 drag-drop
# draft editing (+ 3.4/3.5 weights, 3.6 scoped re-solve on the same page),
# 3.7 room features, 3.10 what-if compare. Read paths render; every mutation
# goes through services (which audits).

POWER_WEIGHT_KEYS = ("home_strength", "gap_strength", "room_moves_strength", "waste_strength")


def _visible_version(request, pk: int) -> TimetableVersion:
    """Dept-scoped version read (hide-don't-confirm), shared by the draft pages."""
    version = get_object_or_404(TimetableVersion, pk=pk)
    scope = _department_scope(getattr(request, "user", None))
    if scope is not None and scope != (version.department or ""):
        raise Http404("No TimetableVersion matches the given query.")
    return version


def _draft_grid_context(request, version, error=None, notice=None, *,
                        focus_session_id=None, focus_part_index="") -> dict:
    from scheduler.assignments_api import resolve_weights
    courses = {s.code: s.course for s in Session.objects.all()}
    rooms_qs = list(Room.objects.all())
    room_types = {r.code: r.type for r in rooms_qs}
    room_names = {r.code: r.name for r in rooms_qs}
    visible_codes = set(services.visible_sessions(request.user).values_list("code", flat=True))
    rows = [{"session_id": r.session_id, "day": r.day, "start": r.start, "end": r.end,
             "room_id": r.room_id, "part_index": r.part_index, "substitute_teacher": r.substitute_teacher}
            for r in version.assignments.all() if r.session_id in visible_codes]
    return {
        "version": version,
        "grid": build_weekgrid(rows, courses, room_types, days=7, room_names=room_names),
        "rooms": list(Room.objects.order_by("code")),
        "error": error,
        "notice": notice,
        "can_write": _can_write(request),
        "weights": resolve_weights(version),
        "profiles": services.SOLVER_PROFILES,
        "days": DAY_NAMES,
        "weight_explanations": services.WEIGHT_EXPLANATIONS,
        "focus_session_id": focus_session_id or "",
        "focus_part_index": focus_part_index or "",
    }


def draft_grid(request, pk: int):
    """3.3 — the drag-drop draft editor. Weights (3.4/3.5) and the scoped
    re-solve (3.6) live on this page too: one surface for reshaping a draft."""
    version = _visible_version(request, pk)
    context = _draft_grid_context(request, version)
    # P1.10: solve telemetry is visible where the solve happens — the
    # per-version page. Newest first, bounded: history, not a dashboard.
    context["solve_runs"] = version.solve_runs.order_by("-created_at")[:10]
    return render(request, "draft_grid.html", context)


def draft_move(request, pk: int):
    """3.3 POST — one dropped block: feasibility via the solver's own `_State`
    (services.check_draft_move), then one audited row edit on the draft.

    The drop target is a (day, slot) cell; the room falls back to the first
    room the solver's legality accepts when the block's own room cannot take
    the slot, so a drop lands somewhere legal instead of dying on room choice.
    """
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    version = _visible_version(request, pk)
    if not _can_write(request):
        return _forbidden_response(request)
    session_id = request.POST.get("session_id", "")
    if (services.department_scope(request.user) is not None
            and not services.visible_sessions(request.user).filter(code=session_id).exists()):
        return HttpResponse(status=404)
    raw_part = (request.POST.get("part_index") or "").strip()
    try:
        part_index = int(raw_part) if raw_part else None
    except ValueError:
        return HttpResponseBadRequest("Invalid part index")
    try:
        to_day = int(request.POST.get("to_day", -1))
    except (TypeError, ValueError):
        to_day = -1
    to_start = request.POST.get("to_start", "")
    posted_room = (request.POST.get("to_room") or "").strip()
    row = services.draft_block(version, session_id, part_index)
    error, chosen = None, None
    if row is None:
        error = "no such block in this draft"
    else:
        # Room preference: an explicit to_room (the explainer's alternative
        # buttons, council F1) is honored first when legal; a bare grid drop
        # keeps the block's own room first; either way the sweep falls back
        # through the remaining rooms in code order.
        candidates = [row.room_id]
        if posted_room and posted_room != row.room_id:
            candidates = [posted_room, row.room_id]
        candidates += [r.code for r in Room.objects.order_by("code") if r.code not in candidates]
        for code in dict.fromkeys(candidates):
            ok, reason = services.check_draft_move(version, session_id, part_index, to_day, to_start, code)
            if ok:
                chosen = code
                break
            error = reason
    if chosen is not None:
        try:
            services.apply_draft_move(getattr(request, "user", None), version,
                                      session_id, part_index, to_day, to_start, chosen,
                                      expected_updated_at=request.POST.get("expected_updated_at"))
            version.refresh_from_db()
            error = None
        except services.DomainError as exc:
            error = "; ".join(exc.errors)
    focus_sid, focus_part = "", ""
    if chosen is not None and error is None:
        focus_sid, focus_part = session_id, raw_part
    context = _draft_grid_context(request, version, error=error,
                                  focus_session_id=focus_sid, focus_part_index=focus_part)
    if error and row is not None:
        from urllib.parse import urlencode
        context["explain_url"] = (reverse("ui:draft_explain", args=[version.pk]) + "?"
                                  + urlencode({"session_id": session_id, "part_index": raw_part,
                                               "to_day": to_day, "to_start": to_start}))
    return render(request, "partials/draft_grid.html", context)


def draft_explain(request, pk: int):
    """Council F1 GET — the placement explainer panel: per-room verdicts verbatim
    from the solver's own `can_place` plus the nearest legal alternatives.
    Read-only by contract (no writes, no audit rows); scoped like the draft page
    itself: hide-don't-confirm on the version, and a department-scoped user
    asking about an invisible session gets a blank 404."""
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])
    version = _visible_version(request, pk)
    session_id = request.GET.get("session_id", "")
    if (services.department_scope(request.user) is not None
            and not services.visible_sessions(request.user).filter(code=session_id).exists()):
        return HttpResponse(status=404)
    raw_part = (request.GET.get("part_index") or "").strip()
    try:
        part_index = int(raw_part) if raw_part else None
    except ValueError:
        return HttpResponseBadRequest("Invalid part index")
    raw_day = (request.GET.get("to_day") or "").strip()
    try:
        to_day = int(raw_day) if raw_day else None
    except ValueError:
        to_day = -1
    data = services.explain_block(version, session_id, part_index,
                                  to_day=to_day, to_start=request.GET.get("to_start", ""))
    return render(request, "partials/draft_explain.html", {
        "version": version, "data": data,
        "can_write": _can_write(request),
        "revision": version.updated_at.isoformat(),
    })


def draft_weights(request, pk: int):
    """3.4/3.5 POST — store a draft's weights profile: an explicit panel submit
    or a named preset button (presets REPLACE the profile, so 'balanced' is how
    you get back to the pinned default)."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    version = _visible_version(request, pk)
    if not _can_write(request):
        return _forbidden_response(request)
    notice, error = None, None
    profile = (request.POST.get("profile") or "").strip()
    if profile:
        weights = services.SOLVER_PROFILES.get(profile)
        if weights is None:
            error = f"unknown profile {profile!r}"
    else:
        weights, error = _weights_from_form(request.POST)
    engine = (request.POST.get("engine") or "").strip()
    if error is None and engine and engine not in ("heuristic", "cpsat"):
        error = f"unknown engine {engine!r} (heuristic/cpsat)"
    if error is None:
        try:
            services.set_version_weights(getattr(request, "user", None), version, weights,
                                         expected_updated_at=request.POST.get("expected_updated_at"),
                                         engine=engine or None)
            notice = "Weights saved — the next solve/re-solve uses them."
        except services.DomainError as exc:
            error = "; ".join(exc.errors)
    return render(request, "partials/draft_grid.html", _draft_grid_context(request, version, error=error, notice=notice))


def _weights_from_form(form) -> tuple[dict, str | None]:
    weights: dict = {}
    for key in POWER_WEIGHT_KEYS:
        raw = (form.get(key) or "").strip()
        if raw == "":
            continue
        try:
            weights[key] = float(raw)
        except ValueError:
            return {}, f"{key} must be a number"
    raw = (form.get("teacher_buffer_min") or "").strip()
    if raw:
        try:
            weights["teacher_buffer_min"] = int(raw)
        except ValueError:
            return {}, "teacher_buffer_min must be a whole number of minutes"
    raw = (form.get("teacher_daily_cap_min") or "").strip()
    if raw:
        try:
            weights["teacher_daily_cap_min"] = int(raw)
        except ValueError:
            return {}, "teacher_daily_cap_min must be a whole number of minutes"
    return weights, None


def draft_pareto(request, pk: int):
    """B4 POST — solve the draft's request under every named profile and the
    draft's own weights; return the frontier panel. Read-only: nothing is
    stored; applying a profile goes through the weights panel (audited)."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    version = _visible_version(request, pk)
    if not _can_write(request):
        return _forbidden_response(request)
    try:
        pareto = services.pareto_proposals(version)
    except services.DomainError as exc:
        return HttpResponse("; ".join(exc.errors), status=400)
    except Exception as exc:  # noqa: BLE001 — the panel must render, not 500
        return HttpResponse(f"alternatives failed: {exc}", status=400)
    return render(request, "partials/draft_pareto.html",
                  {"pareto": pareto, "version": version,
                   "expected_updated_at": version.updated_at.isoformat(),
                   "can_write": _can_write(request)})


def draft_resolve(request, pk: int):
    """3.6 POST — partial re-solve of one draft under a scope picker.

    Scope keys AND together (department / room_type / day); only the targeted
    sessions' rows are replaced, so the rest of the draft is untouched. New
    clashes with untouched rows are exactly what validate_draft reports before
    any publish.
    """
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    version = _visible_version(request, pk)
    if not _can_write(request):
        return _forbidden_response(request)
    scope: dict = {}
    if (request.POST.get("department") or "").strip():
        scope["department"] = request.POST["department"].strip()
    department = services.department_scope(request.user)
    if department is not None:
        if scope.get("department", department) != department:
            return HttpResponse(status=404)
        scope["department"] = department
    if (request.POST.get("room_type") or "").strip():
        scope["room_type"] = request.POST["room_type"].strip()
    raw_day = (request.POST.get("day") or "").strip()
    if raw_day:
        try:
            scope["day"] = int(raw_day)
        except ValueError:
            return render(request, "partials/draft_grid.html",
                          _draft_grid_context(request, version, error="day must be 0-6"))
    notice, error = None, None
    try:
        placed, conflicts = services.solve_and_store(
            version, scope=scope or None, expected_updated_at=request.POST.get("expected_updated_at") or None)
        version.refresh_from_db()
        notice = f"Re-solved {placed} blocks ({conflicts} conflicts) — review before publishing."
    except (ValueError, services.SnapshotVersionConflict) as exc:
        from solver.types import ContractError
        error = str(exc) if not isinstance(exc, ContractError) else str(exc)
    except Exception as exc:  # noqa: BLE001 — the page must render, not 500
        # L-9: a curated solver/domain message is useful; any other exception's
        # text can carry ORM/SQL detail, so it is audited, not reflected.
        from solver.types import ContractError
        error = (str(exc) if isinstance(exc, ContractError)
                 else "the solve failed — the error was recorded for the administrator")
        audit("solve_failed", "TimetableVersion", getattr(version, "pk", None),
              f"{type(exc).__name__}: {str(exc)[:300]}")
    return render(request, "partials/draft_grid.html", _draft_grid_context(request, version, error=error, notice=notice))


def skills_page(request):
    """3.1 — the qualification matrix plus the published-snapshot audit."""
    if request.method == "POST":
        if not _can_write(request):
            return _forbidden_response(request)
        teacher = request.POST.get("teacher", "")
        # Row mode sends every visible course as `seen_course` and the ticked
        # ones as `course`; the single "Grant" form sends one `course` with
        # action=on|off. Both shapes land here — the cell-sized form that used
        # to render per course x teacher was a 6.5 MB page on a real dataset.
        granted = set(request.POST.getlist("course"))
        claimed = set(request.POST.getlist("seen_course"))
        single = request.POST.get("course", "")
        if not claimed and single:
            claimed = {single}
            granted = {single} if request.POST.get("action") != "off" else set()
        try:
            for course in sorted(claimed):
                services.set_skill(getattr(request, "user", None), teacher, course,
                                   course in granted)
            messages.success(request, f"Skills updated for {teacher or 'the teacher'}.")
        except services.DomainError as exc:
            for error in exc.errors:
                messages.error(request, error)
        return redirect("ui:skills_page")
    teachers = sorted(
        set(TeacherSkill.objects.values_list("teacher", flat=True))
        | set(Session.objects.exclude(teacher__isnull=True).exclude(teacher="")
              .values_list("teacher", flat=True)))
    visible_names = services.power_teacher_names(request.user)
    if visible_names is not None:
        teachers = [teacher for teacher in teachers if teacher in visible_names]
    courses = sorted(set(services.visible_sessions(request.user).values_list("course", flat=True)))
    held = set(TeacherSkill.objects.values_list("teacher", "course"))
    matrix = [{"teacher": teacher,
               "skills": [{"course": course, "held": (teacher, course) in held} for course in courses]}
              for teacher in teachers]
    report = services.skills_audit(user=request.user)
    return render(request, "skills.html", {
        "matrix": matrix, "courses": courses, "all_courses": courses,
        "audit_rows": report["rows"][:50], "audit_more": max(0, report["total"] - 50),
        "unqualified": report["unqualified"], "audit_total": report["total"],
        "can_write": _can_write(request),
    })



def teacher_skills(request, teacher: str):
    """HTMX fragment: one teacher's qualification editor.

    Deliberately NOT rendered for every teacher at once — the courses x teachers
    matrix is ~10k cells, and 142 course names repeated per teacher is what made
    /skills/ a multi-megabyte page. The page now shows a summary row per teacher
    and loads this row on demand.
    """
    # L-1: `/skills/` filters its teacher list by `power_teacher_names`; this
    # fragment took the teacher straight from the URL, so any caller could read
    # another department's qualifications by typing a name.
    visible_names = services.power_teacher_names(request.user)
    if visible_names is not None and teacher not in visible_names:
        raise Http404("no teacher with that name")
    courses = sorted(set(services.visible_sessions(request.user).values_list("course", flat=True)))
    held = set(TeacherSkill.objects.filter(teacher=teacher).values_list("course", flat=True))
    return render(request, "partials/teacher_skills.html", {
        "teacher": teacher,
        "skills": [{"course": course, "held": course in held} for course in courses],
        "can_write": _can_write(request),
    })


def availability_page(request):
    """3.9 — preferred/avoided weekly windows per teacher (soft constraints)."""
    if request.method == "POST":
        if not _can_write(request):
            return _forbidden_response(request)
        if request.POST.get("action") == "delete":
            try:
                services.delete_availability(getattr(request, "user", None),
                                             int(request.POST.get("pk") or 0))
                messages.success(request, "Availability window removed.")
            except (ValueError, services.NotFound, services.DomainError):
                messages.error(request, "No such availability window.")
            return redirect("ui:availability_page")
        try:
            day = int(request.POST.get("day", -1))
        except (TypeError, ValueError):
            day = -1
        try:
            services.set_availability(getattr(request, "user", None),
                                      teacher=request.POST.get("teacher", ""),
                                      day=day,
                                      start=request.POST.get("start", ""),
                                      end=request.POST.get("end", ""),
                                      kind=request.POST.get("kind") or "avoid")
            messages.success(request, "Availability window saved — the next solve ranks around it.")
        except services.DomainError as exc:
            for error in exc.errors:
                messages.error(request, error)
        return redirect("ui:availability_page")
    known_teachers = sorted(
        set(Session.objects.exclude(teacher__isnull=True).exclude(teacher="")
            .values_list("teacher", flat=True))
        | set(AppUser.objects.filter(role="teacher").values_list("name", flat=True)))
    visible_names = services.power_teacher_names(request.user)
    rows = TeacherAvailability.objects.order_by("teacher", "day", "start")
    if visible_names is not None:
        known_teachers = [name for name in known_teachers if name in visible_names]
        rows = rows.filter(teacher__in=visible_names)
    return render(request, "availability.html", {
        "rows": rows,
        "known_teachers": known_teachers,
        "days": DAY_NAMES,
        "can_write": _can_write(request),
    })


def compare_page(request):
    """3.10 — two snapshots diffed side by side (moves, adds, removals, load deltas)."""
    scope = _department_scope(getattr(request, "user", None))
    queryset = TimetableVersion.objects.order_by("-id")
    if scope is not None:
        queryset = queryset.filter(department=scope) if scope else queryset.none()
    versions = [{"id": version.pk, "label": f"{version.semester}/{version.department} #{version.pk} ({version.state})"}
                for version in queryset[:60]]
    diff = None
    raw_a, raw_b = request.GET.get("a"), request.GET.get("b")
    if raw_a and raw_b:
        try:
            a_pk, b_pk = int(raw_a), int(raw_b)
            if not 0 < a_pk < 2**63 or not 0 < b_pk < 2**63:
                raise ValueError
        except (TypeError, ValueError):
            return HttpResponseBadRequest("Version IDs must be positive integers")
        a = _visible_version(request, a_pk)
        b = _visible_version(request, b_pk)
        diff = services.compare_versions(a, b, user=request.user)
    return render(request, "compare.html", {"versions": versions, "diff": diff,
                                            "a_pk": raw_a or "", "b_pk": raw_b or "",
                                            "can_write": _can_write(request)})


def room_features(request, pk: int):
    """3.7 POST — replace a room's equipment tags (what the solver enforces)."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    if not _can_write(request):
        return _forbidden_response(request)
    features = [part for part in (request.POST.get("features") or "").split(",") if part.strip()]
    try:
        services.set_room_features(getattr(request, "user", None), pk, features)
        messages.success(request, "Room features saved.")
    except services.NotFound as exc:
        # a hidden room answers exactly like a missing one (H-2)
        raise Http404(str(exc)) from None
    return render(request, "partials/rooms_rows.html",
                  {"rooms": _room_rows(), "can_write": _can_write(request)})


# --- Phase 5: analytics (5.4/5.5), captured errors (5.3), shadow compare (5.6)

def metrics_page(request):
    """Writer-only HTML view of the JSON probes `/metrics/` + `/metrics/db_size/`.

    Calls the probe functions themselves, so the page cannot disagree with what a
    scraper reads. The JSON routes stay anonymous (no PII); this page does not.
    """
    import json

    from scheduler import health

    if not request.user.is_authenticated:
        return redirect("login")
    if not _can_write(request):
        return _forbidden_response(request)
    probes = []
    for title, probe in (("App metrics", health.metrics), ("Database size", health.db_size_estimate)):
        response = probe(request)
        probes.append({"title": title, "ok": response.status_code == 200,
                       "rows": sorted(json.loads(response.content).items())})
    return render(request, "metrics.html", {"probes": probes})


def bench_promotion_page(request):
    """Council F4 — the CP-SAT shadow→champion promotion dashboard, writer-only
    like the metrics page. Reads the append-only bench JSONL and reports the
    trailing all-green streak. Provenance stays honest: bench evidence comes
    from fixture runs, and the heuristic remains the default engine until the
    operator flips it — this page shows receipts, never a flip."""
    from scheduler.bench_engines import promotion_status

    if not request.user.is_authenticated:
        return redirect("login")
    if not _can_write(request):
        return _forbidden_response(request)
    return render(request, "bench_promotion.html", {"status": promotion_status()})


def analytics_page(request):
    """5.4/5.5: utilization + request analytics for the latest published term
    (or ?department=CODE). ?format=csv returns the flat utilization export."""
    from scheduler import analytics
    if not _can_write(request):
        return _forbidden_response(request)
    department = (request.GET.get("department") or "").strip() or None
    scope = _department_scope(request.user)
    if scope is not None:
        if not scope or (department is not None and department != scope):
            raise Http404
        department = scope
    report = analytics.utilization_report(department)
    if request.GET.get("format") == "csv":
        audit("export", "TimetableVersion", report["label"] if report["version"] else "none",
              "utilization analytics CSV")
        response = HttpResponse(analytics.utilization_csv(report),
                                content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="utilization.csv"'
        return response
    return render(request, "analytics.html", {
        "report": report, "requests": analytics.request_analytics(department),
        "department": department or "",
        "depts": sorted({*Room.objects.values_list("home_dept", flat=True).distinct(),
                         *Section.objects.values_list("department", flat=True).distinct()} - {""}),
        "can_write": _can_write(request)})


def errors_page(request):
    """5.3: captured ErrorEvent rows, newest first — the in-app Sentry view."""
    from scheduler.error_report import recent_errors
    if role_of(getattr(request, "user", None)) != "admin":
        return _forbidden_response(request)
    return render(request, "errors.html", {"errors": recent_errors(100),
                                           "can_write": _can_write(request)})


def shadow_page(request):
    """5.6: heuristic-vs-cpsat comparison. GET shows the last SolveRun bench
    rows; POST (write role) runs both engines on the current data now — the
    shadow compare is read-only for snapshots, it records no SolveRun."""
    if role_of(getattr(request, "user", None)) != "admin":
        return _forbidden_response(request)
    from scheduler.analytics import avg_solve_score
    from scheduler.models_publish import SolveRun

    context = {"runs": SolveRun.objects.all()[:25], "avg_scores": avg_solve_score(),
               "result": None, "can_write": _can_write(request)}
    if request.method == "POST":
        if not _can_write(request):
            return _forbidden_response(request)
        # Imported here, not at the top: `solver.cpsat_engine` pulls in OR-Tools,
        # and a plain GET of this page has no engine work to do (it was paying
        # ~0.8 s of import cost for a list of the last 25 runs).
        from export.shadow import compare
        from solver.cpsat_engine import solve_feasibility
        from solver.solver import solve as heuristic_solve
        import time as _time

        request_payload = solver_request_from_db()
        started = _time.perf_counter()
        heur = heuristic_solve(request_payload)
        heur_ms = round((_time.perf_counter() - started) * 1000)
        started = _time.perf_counter()
        cpsat = solve_feasibility(request_payload)
        cpsat_ms = round((_time.perf_counter() - started) * 1000)
        delta = compare(heur["assignments"], cpsat["assignments"], cpsat["conflicts"])
        green = (len(cpsat["assignments"]) >= len(heur["assignments"])
                 and len(cpsat["conflicts"]) <= len(heur["conflicts"]))
        context["result"] = {"heuristic": {"placed": len(heur["assignments"]),
                                           "conflicts": len(heur["conflicts"]),
                                           "score": heur.get("score"), "ms": heur_ms},
                             "cpsat": {"placed": len(cpsat["assignments"]),
                                       "conflicts": len(cpsat["conflicts"]),
                                       "score": cpsat.get("score"), "ms": cpsat_ms},
                             "delta": delta, "green": green}
        audit("shadow_compare", "Timetable", "current",
              f"heuristic {len(heur['assignments'])}p vs cpsat {len(cpsat['assignments'])}p"
              f" ({'green' if green else 'not green'})")
    return render(request, "shadow.html", context)


# --- Phase 6 surface: rollover (6.1), exams (6.2), bookings (6.3),
# blackouts (6.4), swaps (6.5), student calendar (6.6), print cards (6.7),
# widget feed (6.8).

def rollover_page(request):
    """6.1: copy last term's published layout into a new-term draft."""
    if request.method == "POST":
        if not _can_write(request):
            return _forbidden_response(request)
        try:
            draft = services.rollover_term(
                getattr(request, "user", None),
                semester=(request.POST.get("semester") or "").strip(),
                department=(request.POST.get("department") or "").strip(),
                new_semester=(request.POST.get("new_semester") or "").strip(),
                new_department=(request.POST.get("new_department") or "").strip() or None)
        except services.DomainError as exc:
            messages.error(request, f"Rollover refused: {exc.errors[0]}")
            return redirect("ui:publish_page")
        messages.success(request, f"Rolled into {draft.semester}/{draft.department} draft "
                                  f"#{draft.pk} — review, re-solve, publish.")
        return redirect("ui:draft_grid", pk=draft.pk)
    return redirect("ui:publish_page")


def exams_page(request):
    """6.2: exam sittings list + create form."""
    from scheduler.models_surface import ExamSitting
    if request.method == "POST":
        if not _can_write(request):
            return _forbidden_response(request)
        try:
            day = int(request.POST.get("day", ""))
            sitting = services.create_exam_sitting(
                getattr(request, "user", None),
                code=(request.POST.get("code") or "").strip(),
                title=(request.POST.get("title") or "").strip(),
                session_code=(request.POST.get("session") or "").strip(),
                day=day,
                start=(request.POST.get("start") or "").strip(),
                end=(request.POST.get("end") or "").strip(),
                room_code=(request.POST.get("room") or "").strip(),
                invigilator=(request.POST.get("invigilator") or "").strip())
        except (services.DomainError, ValueError) as exc:
            messages.error(request, f"Exam refused: {exc.errors[0] if isinstance(exc, services.DomainError) else exc}")
            return redirect("ui:exams_page")
        messages.success(request, f"Exam {sitting.code} seated at {sitting.start}.")
        return redirect("ui:exams_page")
    return render(request, "exams.html", {
        "exams": ExamSitting.objects.select_related("room", "session"),
        "rooms": Room.objects.order_by("code"),
        "can_write": _can_write(request)})


def bookings_page(request):
    """6.3: ad-hoc TermEvent-based room bookings + this-week list."""
    from datetime import date as _date, timedelta as _td

    from scheduler.models_recurrence import Term, TermEvent
    if request.method == "POST":
        if not _can_write(request):
            return _forbidden_response(request)
        term = Term.objects.filter(
            pk=request.POST.get("term", "")).first() or Term.objects.order_by("pk").first()
        if term is None:
            messages.error(request, "No term exists — create one on the term editor first.")
            return redirect("ui:bookings_page")
        try:
            raw = (request.POST.get("date") or "").strip()
            event = services.create_booking(
                getattr(request, "user", None), term=term,
                title=(request.POST.get("title") or "").strip(),
                room_code=(request.POST.get("room") or "").strip(),
                date=_date.fromisoformat(raw),
                start=(request.POST.get("start") or "").strip(),
                end=(request.POST.get("end") or "").strip(),
                reason=(request.POST.get("reason") or "").strip())
        except (services.DomainError, ValueError) as exc:
            messages.error(request, f"Booking refused: {exc.errors[0] if isinstance(exc, services.DomainError) else exc}")
            return redirect("ui:bookings_page")
        messages.success(request, f"Booked {event.room.code} on {event.start_date} "
                                  f"{event.start}-{event.end}.")
        return redirect("ui:bookings_page")
    today = timezone.localdate()
    week_end = today + _td(days=6)
    return render(request, "bookings.html", {
        "bookings": TermEvent.objects.filter(kind="booking",
                                             start_date__gte=today).order_by("start_date", "start"),
        "week_count": TermEvent.objects.filter(kind="booking", start_date__range=(today, week_end)).count(),
        "terms": Term.objects.order_by("-start_date"), "rooms": Room.objects.order_by("code"),
        "today": today.isoformat(), "can_write": _can_write(request)})


def blackouts_page(request):
    """6.4: scoped closures list + create form."""
    from scheduler.models_surface import BLACKOUT_SCOPES, Blackout
    if request.method == "POST":
        if not _can_write(request):
            return _forbidden_response(request)
        from datetime import date as _date
        try:
            first = _date.fromisoformat((request.POST.get("first_date") or "").strip())
            last = _date.fromisoformat((request.POST.get("last_date") or "").strip())
            blackout = services.create_blackout(
                getattr(request, "user", None),
                scope_kind=(request.POST.get("scope_kind") or "").strip(),
                scope_value=(request.POST.get("scope_value") or "").strip(),
                first_date=first, last_date=last,
                reason=(request.POST.get("reason") or "").strip())
        except (services.DomainError, ValueError) as exc:
            messages.error(request, f"Blackout refused: {exc.errors[0] if isinstance(exc, services.DomainError) else exc}")
            return redirect("ui:blackouts_page")
        messages.success(request, f"Blackout #{blackout.pk} recorded ({blackout}).")
        return redirect("ui:blackouts_page")
    return render(request, "blackouts.html", {
        "blackouts": Blackout.objects.all(), "scopes": dict(BLACKOUT_SCOPES),
        "room_types": ["theory", "lab"],
        "depts": sorted({*Room.objects.values_list("home_dept", flat=True).distinct()} - {""}),
        "rooms": Room.objects.order_by("code"), "today": timezone.now().date().isoformat(),
        "can_write": _can_write(request)})


def swap_request_view(request):
    """6.5: a teacher files a two-party swap proposal (consent comes next)."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    teacher = (request.POST.get("teacher") or "").strip()
    counterpart = (request.POST.get("counterpart") or "").strip()
    user = getattr(request, "user", None)
    if role_of(user) not in WRITE_ROLES and teacher and teacher != getattr(user, "username", ""):
        # a teacher may only propose their own side of a swap (same rule as
        # the flag form's resolve_request_teacher)
        from scheduler.services import resolve_request_teacher
        try:
            teacher = resolve_request_teacher(user, teacher, _can_write(request))
        except services.DomainError as exc:
            messages.error(request, f"Swap refused: {exc.errors[0]}")
            return redirect("ui:requests")
    try:
        day = (request.POST.get("day") or "").strip()
        duration = (request.POST.get("duration") or "").strip()
        change = services.request_swap(
            user, teacher=teacher, counterpart=counterpart,
            note=(request.POST.get("note") or "").strip(),
            day=int(day) if day else None,
            start=(request.POST.get("start") or "").strip() or None,
            duration=int(duration) if duration else None,
            room=(request.POST.get("room") or "").strip() or None)
    except (services.DomainError, ValueError) as exc:
        messages.error(request, f"Swap refused: {exc.errors[0] if isinstance(exc, services.DomainError) else 'invalid day or duration'}")
        return redirect("ui:requests")
    messages.success(request, f"Swap #{change.pk} proposed — {counterpart} must consent "
                              "before it reaches the admin queue.")
    return redirect("ui:requests")


def swap_consent_view(request, pk: int):
    """6.5: the counterpart teacher consents (identity-checked in the service)."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    try:
        change = services.consent_swap(getattr(request, "user", None), pk)
    except services.NotFound:
        raise Http404(f"no swap #{pk}") from None
    except services.DomainError as exc:
        messages.error(request, f"Consent refused: {exc.errors[0]}")
        return redirect("ui:requests")
    messages.success(request, f"Swap #{change.pk} consented — it is in the admin queue now.")
    return redirect("ui:requests")


def swap_candidates_view(request):
    """Council F3 GET — the swap marketplace panel for one of the caller's
    published blocks: qualified, free colleagues whose block the caller can
    take in return. Read-only discovery; the card's Request button posts the
    chosen pair through the existing two-party swap_request_view, which
    notifies the counterpart and lands the caller on /requests/ where the
    live status (awaiting consent / consented / queued) is already shown."""
    session_id = request.GET.get("session_id", "")
    try:
        data = services.swap_candidates(getattr(request, "user", None), session_id)
    except services.DomainError as exc:
        return render(request, "partials/swap_candidates.html",
                      {"error": exc.errors[0], "session_id": session_id})
    return render(request, "partials/swap_candidates.html", {"data": data})


def student_calendar(request, student_id: int):
    """6.6: one student's combined week — the pattern grid plus this week's
    dated occurrences, merged across every enrolled section."""
    from datetime import timedelta as _td

    from scheduler.models import Student
    from scheduler.student_timetable import DAY_NAMES as FULL_DAYS, student_timetable_data

    student = get_object_or_404(Student, id=student_id)
    if not AppUser.can_view_student(request.user, student):
        raise Http404  # a hidden row looks exactly like a missing one
    version, courses, timetable = student_timetable_data(student)
    # Apply the term's dated meeting moves/cancellations and scoped closures.
    today = timezone.localdate()
    monday = today - _td(days=today.weekday())
    from scheduler.calendars import student_calendar_rows
    dated = student_calendar_rows(student, today, monday + _td(days=6))
    return render(request, "student_calendar.html", {
        "student": student, "version": version, "rows": timetable,
        "dated": dated, "full_days": FULL_DAYS,
        "courses": {c["course"] for c in courses}})


def _card_rows(rows) -> list:
    """Normalize solver-shaped (teacher) and student-timetable rows into one
    card shape: {day_name, start, end, course, room}."""
    from scheduler.models import Session
    from scheduler.timeslots import DAY_NAMES

    courses = {s.code: s.course for s in Session.objects.all()}
    out = []
    for r in rows:
        day = r.get("day_name") or (DAY_NAMES[r["day"]] if isinstance(r.get("day"), int) else r.get("day", ""))
        out.append({"day_name": day, "start": r["start"], "end": r["end"],
                    "course": r.get("course") or courses.get(r.get("session_id", ""), r.get("session_id", "")),
                    "room": r.get("room") or r.get("room_id", "")})
    out.sort(key=lambda r: (str(r["day_name"]), r["start"]))
    return out


def print_card(request):
    """6.7: one-click printable personal timetable (?teacher=NAME | ?student=ID)."""
    from scheduler.models import Student
    title, rows, sub = "", [], ""
    teacher = (request.GET.get("teacher") or "").strip()
    student_id = (request.GET.get("student") or "").strip()
    label, saved = _saved_assignments()
    # A printed card leaves the building as paper; it must say what it is.
    provenance = _export_provenance(request)
    if teacher and label is not None:
        if (role_of(getattr(request, "user", None)) != "admin"
                and teacher not in services.teacher_names(getattr(request, "user", None))):
            raise Http404
        rows = _card_rows(_only_teacher(saved, teacher))
        title, sub = f"Teaching timetable — {teacher}", ""
    elif student_id.isdigit():
        from scheduler.student_timetable import student_timetable_data
        student = Student.objects.filter(pk=int(student_id)).first()
        if student is None:
            raise Http404("no such student")
        if not AppUser.can_view_student(request.user, student):
            raise Http404  # a hidden row looks exactly like a missing one
        _version, _courses, raw_rows = student_timetable_data(student)
        rows = _card_rows(raw_rows)
        title = f"Timetable — {student.roll_number} ({student.name})"
        sub = f"{student.department}/{student.semester}"
    if not title:
        return HttpResponse("specify ?teacher=NAME or ?student=ID", status=400)
    sub = f"{sub} · {provenance_line(provenance)}".strip(" ·")
    audit("export", "TimetableVersion", label or "none", f"print card: {title}")
    return render(request, "print_card.html", {"title": title, "sub": sub, "rows": rows,
                                               "provenance": provenance_line(provenance)})


def palette_search(request):
    """JSON lookup for ⌘K — rooms and people by typed prefix (read-only navigation)."""
    from django.db.models import Q
    from scheduler.models import Room, Session
    from scheduler.models_version import AppUser

    q = (request.GET.get("q") or "").strip()
    if len(q) < 2:
        return JsonResponse({"items": []})
    items = []
    for room in Room.objects.filter(Q(code__icontains=q) | Q(name__icontains=q)).order_by("code")[:6]:
        items.append({"label": f"Room {room.code}", "href": reverse("ui:rooms")})
    for person in AppUser.objects.filter(Q(name__icontains=q) | Q(user__username__icontains=q)).order_by("name")[:6]:
        items.append({"label": f"Person {person.name}", "href": reverse("ui:teachers")})
    for sess in Session.objects.filter(Q(course__icontains=q) | Q(code__icontains=q)).order_by("code")[:4]:
        items.append({"label": f"Session {sess.course}", "href": reverse("ui:sessions")})
    return JsonResponse({"items": items[:12]})


def widget_feed(request, token: str):
    """6.8: tiny signed JSON feed for lock-screen widgets (no session)."""
    from scheduler.widget_tokens import feed_for
    payload = feed_for(token)
    if payload is None:
        return JsonResponse({"error": "invalid or expired feed token"}, status=404)
    return JsonResponse(payload)
