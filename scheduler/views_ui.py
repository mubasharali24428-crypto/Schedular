"""A3 UI views — the layer that was missing.

A3 delivered ten templates and `config/urls.py` still held `urlpatterns = []`, so
nothing rendered: no view called `render()`, no URL name the templates reference
existed. This module (and `views_ui_urls.py`) is that missing layer, written by A0
as an unblock and owned by A3 from here.

Two rules are kept deliberately:
* `export.build()` is A5's function — the UI calls it and shapes nothing itself;
* a window's `applies_to` is forced to carry a MOCK:/OFFICIAL: label, so the window
  editor can never write an unlabelled timing (AGENTS.md "MOCK tag or fail").
"""

from __future__ import annotations

import csv
import io
import os
import secrets
import tempfile
from django.conf import settings as dj_settings
from django.contrib import messages
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import transaction
from django.http import HttpResponse, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from export.build import to_csv as export_to_csv  # A5's; UI never implements export
from export.formats import build_ics as export_to_ics  # A5's; UI never implements export
from export.formats import build_pdf_html as export_to_pdf  # A5's; UI never implements export
from scheduler.assignments_api import solve_and_store, solver_request_from_db
from scheduler.ics_tokens import teacher_from  # P51: signed per-teacher ICS subscriptions
from scheduler.models import ChangeRequest, Room, Session
from scheduler.models_audit import AuditLog, audit_entry
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.models_windows import RoomWindow
from scheduler.notify import notify_publish, notify_repair_applied, notify_request_waiting
from scheduler.reschedule_api import RescheduleError, apply, preview, published_version  # S11-R4 repair flow
from scheduler.rules_api import validate_session, validate_window
from scheduler.security import WRITE_ROLES, audit_context, role_of  # actor+IP for the request (FaceScope audit pattern)
from solver.types import ContractError  # plan-gate errors surface as admin messages, not 500s

DAY_LETTERS = {"M": 0, "T": 1, "W": 2, "TH": 3, "F": 4, "S": 5, "SU": 6}
DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
SLOTS_PER_DAY = 20  # 08:00-18:00 in 30-minute steps

# State changes only ever via POST/DELETE (FaceScope parity: a GET must never
# mutate — it bypasses CSRF and prefetchers can trigger it).
SAFE_ONLY = ("GET", "HEAD", "OPTIONS")
MUTATING = ("POST", "DELETE", "PUT", "PATCH")


def audit(action: str, entity: str, entity_id, note: str = "") -> None:
    """A1 S9's audit log had no writer either; every mutation below writes one.

    Actor and IP come from the request context set by SecurityMiddleware, so
    no call site can forget who did it (FaceScope audit_service rule); outside
    a request (management commands) it records as "system".
    """
    actor, ip = audit_context()
    AuditLog.objects.create(
        **audit_entry(actor=actor, action=action, entity=entity, entity_id=str(entity_id), note=note),
        ip_address=ip,
    )


def _can_write(request) -> bool:
    # Display-layer only (defense in depth, not the security boundary):
    # SecurityMiddleware already 403s teacher POSTs; this just hides the buttons.
    return role_of(getattr(request, "user", None)) in WRITE_ROLES


# --- P46: notification wiring (site toggles, no new model) ------------------
# NOTIFY_ON_PUBLISH / NOTIFY_ON_REQUEST / NOTIFY_ON_REPAIR, read at call time,
# default True. No-SMTP-env (blank or Django's "localhost" default) = disabled.
NOTIFY_TOGGLES = (
    ("NOTIFY_ON_PUBLISH", "Publish notifications"),
    ("NOTIFY_ON_REQUEST", "Request notifications"),
    ("NOTIFY_ON_REPAIR", "Repair notifications"),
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
    to = (getattr(getattr(request, "user", None), "email", "") or "").strip()
    if not to:
        return
    try:
        send(to)
    except Exception as exc:
        audit("notify_failed", toggle, to, str(exc)[:200])



def parse_days(value: str) -> list:
    """'MWF' / 'MTWThF' / '0,2,4' -> [0, 2, 4]. Never guesses: unparsable -> []."""
    text = (value or "").strip()
    if not text:
        return []
    if all(part.strip().isdigit() for part in text.split(",")):
        return sorted({int(part) for part in text.split(",") if 0 <= int(part) <= 6})
    tokens = []
    remaining = text.upper().replace(",", "").replace(" ", "")
    while remaining:
        for token in ("TH", "SU", "M", "T", "W", "F", "S"):
            if remaining.startswith(token):
                tokens.append(DAY_LETTERS[token])
                remaining = remaining[len(token):]
                break
        else:
            return []
    return sorted(set(tokens))


def labelled(applies_to: str) -> str:
    """Window labels must say where the timing comes from."""
    text = (applies_to or "").strip()
    if text.upper().startswith(("MOCK:", "OFFICIAL:")):
        return text
    return f"MOCK:{text or 'all'}"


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


def dashboard(request):
    from solver.util import summary as util_summary
    from solver.util import utilization
    label, saved = _saved_assignments()
    rooms = list(Room.objects.prefetch_related("window_rows").all())
    sessions = list(Session.objects.all())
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
    grid = None
    if saved:
        grid = build_weekgrid(
            saved,
            {s.code: s.course for s in sessions},
            {r.code: r.type for r in rooms})
    return render(request, "dashboard.html", {
        "can_write": _can_write(request),
        "kpi": {
            "sections": Section.objects.count(),
            "rooms": len(rooms),
            "sessions": len(sessions),
            "windows": RoomWindow.objects.count(),
            "requests": ChangeRequest.objects.filter(status="pending").count(),
        },
        "sessions": sessions[:5],
        "label": label or "draft",
        "grid": grid,
        "heatmap": heatmap,
        "util_note": util_note,
    })


def sessions(request):
    if request.method == "POST":
        payload = {
            "course": request.POST.get("course", "").strip(),
            "duration_min": request.POST.get("duration_min", ""),
            "section_ids": [part.strip() for part in request.POST.get("section_ids", "").split(",") if part.strip()],
            "is_merged": request.POST.get("is_merged") == "true",
        }
        errors = [] if payload["course"] else ["course is required"]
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
        if duration is not None:
            errors.extend(validate_session({**payload, "duration_min": duration}))
        if errors:
            for error in errors:
                messages.error(request, f"Session not created — {error}")
        else:
            code = f"S{Session.objects.count() + 1}"
            session = Session.objects.create(
                code=code,
                course=payload["course"],
                duration_min=duration,
                is_merged=payload["is_merged"],
                section_ids=payload["section_ids"],
                combined_strength=strength,
                required_room_type=request.POST.get("required_room_type") or None,
                windows_group=request.POST.get("windows_group") or None,
            )
            audit("create", "Session", session.pk, f"{session.code} {session.course}")
            if request.POST.get("room_id"):
                messages.info(request, "Room assignment is produced by the solver and is not stored on the session.")
            messages.success(request, f"Session {session.code} created (merge {'ON' if session.is_merged else 'OFF'}).")
        return render(request, "partials/sessions_grid.html", {"sessions": Session.objects.all(), "can_write": _can_write(request)})
    return render(request, "sessions.html", {"sessions": Session.objects.all(), "can_write": _can_write(request)})


def sessions_partial(request):
    """Inner-table response for the dashboard's innerHTML swap."""
    return render(request, "partials/sessions_table.html", {"sessions": Session.objects.all(), "can_write": _can_write(request)})


def session_delete(request, pk: int):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    session = get_object_or_404(Session, pk=pk)
    audit("delete", "Session", session.pk, session.code)
    session.delete()
    messages.success(request, "Session deleted.")
    return render(request, "partials/sessions_grid.html", {"sessions": Session.objects.all(), "can_write": _can_write(request)})


def rooms(request):
    if request.method == "POST":
        code = request.POST.get("code", "").strip() or request.POST.get("name", "").strip()
        errors = [] if code else ["Room not created — code is required"]
        try:
            capacity = int(request.POST.get("capacity") or 0)
            if capacity <= 0:
                errors.append("capacity must be a positive number")
        except (TypeError, ValueError):
            capacity = 0
            errors.append("capacity must be a number")
        room_type = request.POST.get("type") or "theory"
        if room_type not in ("theory", "lab"):
            errors.append("type must be theory or lab")
        if errors:
            for error in errors:
                messages.error(request, error)
        else:
            room, created = Room.objects.get_or_create(
                code=code,
                defaults={
                    "capacity": capacity,
                    "type": room_type,
                    "home_dept": request.POST.get("home_dept", "").strip() or "—",
                },
            )
            audit("create" if created else "noop", "Room", room.pk, room.code)
            messages.success(request, f"Room {room.code} {'created' if created else 'already exists'}.")
        return render(request, "partials/rooms_grid.html", {"rooms": Room.objects.all(), "can_write": _can_write(request)})
    return render(request, "rooms.html", {"rooms": Room.objects.all(), "can_write": _can_write(request)})


def rooms_partial(request):
    return render(request, "partials/rooms_table.html", {"rooms": Room.objects.all(), "can_write": _can_write(request)})


def room_delete(request, pk: int):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    room = get_object_or_404(Room, pk=pk)
    audit("delete", "Room", room.pk, room.code)
    room.delete()
    return render(request, "partials/rooms_grid.html", {"rooms": Room.objects.all(), "can_write": _can_write(request)})


def sections(request):
    if request.method == "POST":
        code = request.POST.get("name", "").strip()
        if not code:
            messages.error(request, "Section not created — name is required")
        else:
            section, created = Section.objects.get_or_create(
                code=code,
                defaults={"semester": request.POST.get("semester", "").strip() or "—",
                          "department": request.POST.get("department", "").strip() or "—"},
            )
            audit("create" if created else "noop", "Section", section.pk, section.code)
            messages.success(request, f"Section {section.code} {'created' if created else 'already exists'}.")
        return render(request, "partials/sections_grid.html", {"sections": sections_context(), "can_write": _can_write(request)})
    return render(request, "sections.html", {"sections": sections_context(request.GET.get("semester") or None), "can_write": _can_write(request)})


def section_delete(request, pk: int):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    section = get_object_or_404(Section, pk=pk)
    audit("delete", "Section", section.pk, section.code)
    section.delete()
    return render(request, "partials/sections_grid.html", {"sections": sections_context(), "can_write": _can_write(request)})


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
        room_types = {r.code: r.type for r in Room.objects.all()}
        grid = build_weekgrid(grid_rows,
                              {code_: s.course for code_, s in sessions.items()},
                              room_types)
    grouped = [(name, [r for r in rows if r["day"] == name])
               for name in (DAY_NAMES[d] for d in range(5))]
    return render(request, "section_timeline.html", {"can_write": _can_write(request),
                "section": section, "version": version, "grid": grid,
                "grouped": [(name, day_rows) for name, day_rows in grouped if day_rows],
                "total": len(rows)})


def _minutes(hhmm: str):
    try:
        hours, mins = (int(part) for part in str(hhmm).split(":"))
        return hours * 60 + mins
    except (AttributeError, TypeError, ValueError):
        return None


def open_slots() -> int:
    """Half-hour slots a week genuinely has room for, counted from the window data."""
    total = 0
    for room in Room.objects.all():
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


def teacher_rows() -> list:
    counts: dict = {}
    for name in ChangeRequest.objects.values_list("teacher", flat=True):
        counts[name] = counts.get(name, 0) + 1
    return [
        {"id": user.pk, "name": user.name, "role": user.role, "erp_id": user.erp_id,
         "requests": counts.get(user.name, 0)}
        for user in AppUser.objects.filter(role="teacher")
    ]


def teachers(request):
    return render(request, "teachers.html", {
        "can_write": _can_write(request),
        "teachers": teacher_rows(),
        "kpi": {
            "teachers": AppUser.objects.filter(role="teacher").count(),
            "with_requests": ChangeRequest.objects.values("teacher").distinct().count(),
            "open_slots": open_slots(),
        },
    })


def teachers_partial(request):
    return render(request, "partials/teachers_table.html", {"teachers": teacher_rows()})


def windows(request):
    if request.method == "POST":
        days = parse_days(request.POST.get("days", ""))
        payload = {"days": days, "start": request.POST.get("start", ""), "end": request.POST.get("end", "")}
        errors = validate_window(payload)
        room = Room.objects.filter(code=request.POST.get("room_id", "").strip()).first()
        if room is None:
            errors.append(f"no room with code {request.POST.get('room_id', '')!r}")
        if errors:
            for error in errors:
                messages.error(request, f"Window not added — {error}")
        else:
            window = RoomWindow.objects.create(
                room=room, days=days, start=payload["start"], end=payload["end"],
                applies_to=labelled(request.POST.get("applies_to", "")),
            )
            audit("create", "RoomWindow", window.pk, f"{room.code} {window.start}-{window.end} {window.applies_to}")
            messages.success(request, f"Window added for {room.code} labelled {window.applies_to}.")
        return render(request, "partials/windows_grid.html", {"windows": RoomWindow.objects.select_related("room"), "can_write": _can_write(request)})
    return render(request, "windows.html", {"windows": RoomWindow.objects.select_related("room"), "can_write": _can_write(request)})


def window_delete(request, pk: int):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    window = get_object_or_404(RoomWindow, pk=pk)
    audit("delete", "RoomWindow", window.pk, str(window))
    window.delete()
    messages.success(request, "Window deleted.")
    return render(request, "partials/windows_grid.html", {"windows": RoomWindow.objects.select_related("room"), "can_write": _can_write(request)})


def requests_page(request):
    return render(request, "requests.html", {"requests": ChangeRequest.objects.all().order_by("-id"), "can_write": _can_write(request)})


def request_decide(request, pk: int, status: str):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    change = get_object_or_404(ChangeRequest, pk=pk)
    change.status = status
    change.save(update_fields=["status"])
    audit("approve" if status == "approved" else "reject", "ChangeRequest", change.pk, change.teacher)
    messages.success(request, f"Request {change.pk} {status}.")
    return render(request, "partials/requests_grid.html", {"requests": ChangeRequest.objects.all().order_by("-id"), "can_write": _can_write(request)})


def publish_page(request):
    label, placements = _flag_placements()
    return render(request, "publish.html", {"drafts": _versions("draft"), "published": _versions("published"),
                                            "flag_label": label, "placements": placements,
                                            "can_write": _can_write(request)})


def _versions(state: str) -> list:
    return [
        {"id": version.pk, "type": "version", "name": f"{version.semester}/{version.department}",
         "details": version.created_at.strftime("%Y-%m-%d %H:%M") if version.created_at else "—",
         "status": version.state}
        for version in TimetableVersion.objects.filter(state=state).order_by("-id")
    ]


def publish_version(request, pk: int):
    """Publishing supersedes: (semester, department, state) is unique, so the previously
    published version for the same semester/department is archived first, never deleted.
    The solve is persisted under the version at publish time, so exports read the saved
    snapshot — an archived version exports what was published, not today's data."""
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    version = get_object_or_404(TimetableVersion, pk=pk)
    if version.assignments.exists():
        # S11-R4: a repaired draft already carries its validated snapshot (D2) —
        # re-solving here would silently drop the repair the admin just applied.
        placed, conflicts, how = version.assignments.count(), 0, "stored repaired snapshot kept"
    else:
        placed, conflicts = solve_and_store(version)
        how = "solved from current data"
    with transaction.atomic():
        superseded = TimetableVersion.objects.filter(
            semester=version.semester, department=version.department, state="published"
        ).exclude(pk=version.pk)
        for previous in superseded:
            previous.state = "archived"
            previous.save(update_fields=["state"])
            audit("archive", "TimetableVersion", previous.pk, f"superseded by {version.pk}")
        version.state = "published"
        version.save(update_fields=["state"])
    audit("publish", "TimetableVersion", version.pk, f"{placed} assignments persisted, {conflicts} conflicts ({how})")
    _maybe_notify(request, "NOTIFY_ON_PUBLISH",
                  lambda to: notify_publish(f"{version.semester}/{version.department}", to))
    messages.success(request, f"{version.semester}/{version.department} published (ERP reads published only).")
    response = HttpResponse(status=204)
    response["HX-Redirect"] = reverse("ui:publish_page")
    return response


def archive_version(request, pk: int):
    if request.method not in MUTATING:
        return HttpResponseNotAllowed(["POST", "DELETE"])
    version = get_object_or_404(TimetableVersion, pk=pk)
    version.state = "archived"
    version.save(update_fields=["state"])
    audit("archive", "TimetableVersion", version.pk, str(version))
    messages.success(request, f"{version.semester}/{version.department} archived (history kept).")
    response = HttpResponse(status=204)
    response["HX-Redirect"] = reverse("ui:publish_page")
    return response


def export_page(request):
    return render(request, "export.html", {"can_write": _can_write(request)})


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


def _saved_assignments(semester: str | None = None, department: str | None = None) -> tuple[str, list] | tuple[None, None]:
    """The published version's persisted rows, or (None, None) when nothing is saved.

    Exports prefer the snapshot: publishing solved and stored the rows, so the
    export shows exactly what was published. The live-solve fallback exists only
    for the draft workflow (no published version yet) and is labelled as such.

    P30: (semester, department) scopes to that term's published version so a
    dual-published DB exports each dept's own snapshot; no args = global-latest
    (today's behavior). The export page has no version-picker UI yet (P23b/A3
    backlog), so it calls this unscoped — documented fallback, not a bug.
    """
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


GRID_DAY_START_MIN = 8 * 60  # mirrors solver/grid.py DAY_START_MIN (data, not import)
GRID_SLOT_MIN = 30


def build_weekgrid(rows: list, courses: dict, room_types: dict) -> dict:
    """Solver-shaped assignment rows -> weekgrid partial dict (pure, Mon-Fri).

    `courses`: session_id -> course name; `room_types`: room_id -> theory/lab.
    Lookups are caller-owned bulk dicts (P75: no per-row queries in here).
    Rows outside Mon-Fri or the 08:00-18:00 grid are dropped (solver never
    emits them; the drop is fail-safe, never silent-moved).
    """
    slots = [f"{(GRID_DAY_START_MIN + i * GRID_SLOT_MIN) // 60:02d}:"
             f"{(GRID_DAY_START_MIN + i * GRID_SLOT_MIN) % 60:02d}"
             for i in range(20)]
    blocks = []
    for row in rows:
        day = row.get("day")
        start = _minutes(row.get("start"))
        end = _minutes(row.get("end"))
        if not isinstance(day, int) or day < 0 or day > 4 or start is None or end is None:
            continue
        slot = (start - GRID_DAY_START_MIN) // GRID_SLOT_MIN
        if slot < 0 or start >= 18 * 60:
            continue
        span = max(1, round((end - start) / GRID_SLOT_MIN))
        room_id = row.get("room_id", row.get("room", ""))
        session_id = row.get("session_id", row.get("session", ""))
        blocks.append({
            "day": day, "row": slot + 2, "span": span,
            "session_id": session_id,
            "title": courses.get(session_id, session_id),
            "subtitle": f"{row.get('start')}-{row.get('end')} · {room_id}",
            "kind": room_types.get(room_id, "theory"),
            "merged": False, "substitute": row.get("substitute_teacher"),
            "url": None,
        })
    return {
        "days": [{"index": d, "name": name} for d, name in enumerate(DAY_NAMES[:5])],
        "slots": slots, "blocks": blocks,
    }


def timetable_grid(request):
    """Week-grid page for the published snapshot (Phase A2)."""
    label, saved = _saved_assignments()
    if label is None:
        return render(request, "grid.html", {"can_write": _can_write(request),
                                             "grid": None, "label": "draft"})
    courses = {s.code: s.course for s in Session.objects.all()}
    room_types = {r.code: r.type for r in Room.objects.all()}
    return render(request, "grid.html", {"can_write": _can_write(request),
                                         "grid": build_weekgrid(saved, courses, room_types),
                                         "label": label})


def export_csv(request):
    """Real CSV download: the published version's saved rows when one exists,
    otherwise a fresh solve of the current DB state (labelled draft)."""
    label, saved = _saved_assignments()
    if label is not None:
        audit("export", "TimetableVersion", label, f"{len(saved)} saved rows")
        response = HttpResponse(export_to_csv(saved, version=label), content_type="text/csv")
        response["Content-Disposition"] = f'attachment; filename="timetable-{label}.csv"'
        return response

    from solver.engine import solve_current  # local import: solver is heavy, UI must load without it

    payload = _solver_request_from_db()
    if not payload["sessions"]:
        return render(request, "partials/export_output.html", {
            "format": "CSV", "rows": 0, "version": "draft",
            "note": "no sessions stored yet — add sessions first, then export",
        })
    result = solve_current(payload)
    audit("export", "Timetable", "draft-live-solve", f"{len(result['assignments'])} rows, {len(result['conflicts'])} conflicts")
    response = HttpResponse(export_to_csv(result["assignments"], version="draft"), content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="timetable-draft.csv"'
    return response


def export_pdf(request):
    """Print-ready HTML timetable from the saved published rows (browser prints
    it to PDF; a binary writer would need an A0 library sign-off)."""
    label, saved = _saved_assignments()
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
    label, saved = _saved_assignments()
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


# --- S11-R4: disruption repair (`/reschedule/`) ------------------------------


RESCHEDULE_KINDS = (
    ("room_unavailable", "Room unavailable"),
    ("equipment_failure", "Equipment failure"),
    ("instructor_absent", "Instructor absent"),
)
# extra_class is solver-supported (spec §2.2) but deliberately not in the form yet:
# applying one stores rows for a session with no DB row behind it (phantom on export).
# S11 backlog: create the Session row at apply time, then add the kind to the form.


def _published_for_repair():
    return TimetableVersion.objects.filter(state="published").order_by("-id").first()


def _reschedule_context(request, form=None) -> dict:
    teachers = sorted({s.teacher for s in Session.objects.exclude(teacher__isnull=True).exclude(teacher="")})
    return {
        "can_write": _can_write(request),
        "published": _published_for_repair(),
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
    raise ValueError(f"unknown disruption kind {kind!r}")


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


def reschedule_preview(request):
    """POST-only plan against the published snapshot; renders the result partial."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    context = _reschedule_context(request, request.POST)
    try:
        plan = preview(_events_from_form(request.POST))
    except (ContractError, RescheduleError, ValueError) as exc:
        context["error"] = str(exc)
        return render(request, "partials/reschedule_result.html", context)
    context["plan"] = plan
    context["display_changes"] = _display_changes(plan)
    total = plan["stats"]["total"]
    context["change_rate"] = round(100 * plan["stats"]["changed"] / total) if total else 0
    # Phase B: before/after mini-grids (same component as /grid/); moved
    # blocks outlined via wg-changed. Two bulk lookups, no per-row queries.
    _, saved = _saved_assignments()
    courses = {s.code: s.course for s in Session.objects.all()}
    room_types = {r.code: r.type for r in Room.objects.all()}
    changed_ids = {c["session_id"] for c in plan["changes"]}
    context["grid_before"] = build_weekgrid(saved or [], courses, room_types)
    grid_after = build_weekgrid(plan["assignments"], courses, room_types)
    for block in grid_after["blocks"]:
        if block["session_id"] in changed_ids:
            block["changed"] = True
    context["grid_after"] = grid_after
    audit(
        "reschedule_preview",
        "TimetableVersion",
        context["published"].pk,
        f"{plan['stats']['changed']} of {total} blocks would change",
    )
    return render(request, "partials/reschedule_result.html", context)


def reschedule_apply(request):
    """POST-only: apply the previewed events → NEW draft → redirect to publish."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    try:
        draft, stats = apply(_events_from_form(request.POST))
    except (ContractError, RescheduleError, ValueError) as exc:
        messages.error(request, f"Reschedule failed: {exc}")
        if request.headers.get("HX-Request"):
            response = HttpResponse(status=204)
            response["HX-Redirect"] = reverse("ui:reschedule_page")
            return response
        return redirect("ui:reschedule_page")
    audit("reschedule_apply", "TimetableVersion", draft.pk, f"{stats['changed']} of {stats['total']} blocks changed")
    _maybe_notify(request, "NOTIFY_ON_REPAIR",
                  lambda to: notify_repair_applied(f"{draft.semester}/{draft.department}", stats["changed"], stats["total"], to))
    messages.success(
        request,
        f"Repair draft created ({stats['changed']} of {stats['total']} blocks changed) — review and publish it.",
    )
    if request.headers.get("HX-Request"):
        response = HttpResponse(status=204)
        response["HX-Redirect"] = reverse("ui:publish_page")
        return response
    return redirect("ui:publish_page")


# --- P17: bulk import page (/import/) ---------------------------------------

IMPORT_TTL = 600  # preview token lifetime in seconds; confirm consumes it once


def _import_spec(kind):
    """(HEADER, validate_row, command) for a kind; unknown kinds are a clean error."""
    if kind == "rooms":
        from scheduler.management.commands.import_rooms import HEADER, validate_row
        return HEADER, validate_row, "import_rooms"
    if kind == "sessions":
        from scheduler.management.commands.import_sessions import HEADER, validate_row
        return HEADER, validate_row, "import_sessions"
    raise ValueError(f"unknown import kind {kind!r} (rooms/sessions only)")


def _validate_import(kind, raw):
    """Dry-run over uploaded bytes: (ok, bad, teachers, error). Never writes."""
    header, validate_row, _ = _import_spec(kind)
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        names, rows = reader.fieldnames, list(reader)
    except (UnicodeDecodeError, AttributeError):
        return [], [], [], "upload is not valid UTF-8 CSV"
    if names != header:
        return [], [], [], f"bad header {names} (want {header})"
    ok, bad = [], []
    for i, row in enumerate(rows, start=2):
        parsed, reason = validate_row(row, i)
        if reason:
            bad.append(reason)
        else:
            ok.append(parsed)
    teachers = sorted({p["teacher"] for p in ok}) if kind == "sessions" else []
    return ok, bad, teachers, ""


def import_page(request):
    """Upload cards. Read-only: preview validates, apply writes."""
    return render(request, "import.html", {"kinds": ["rooms", "sessions"],
                                          "can_write": _can_write(request)})


def import_preview(request, kind):
    """POST-only multipart upload -> dry-run report partial; bytes stay server-side."""
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    try:
        _import_spec(kind)
    except ValueError as exc:
        return render(request, "partials/import_result.html", {"kind": kind, "error": str(exc)})
    upload = request.FILES.get("csv")
    if upload is None:
        return render(request, "partials/import_result.html", {"kind": kind, "error": "choose a CSV file first"})
    raw = upload.read()
    ok, bad, teachers, error = _validate_import(kind, raw)
    context = {"kind": kind, "ok": len(ok), "bad": bad[:50], "rejected": len(bad),
               "more": max(0, len(bad) - 50), "teachers": teachers, "error": error or None,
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
    try:
        _, _, command = _import_spec(kind)
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("ui:import_page")
    key = f"import:{kind}:{request.POST.get('token', '')}"
    raw = cache.get(key)
    cache.delete(key)  # one-time: re-posting the token never re-writes
    if raw is None:
        messages.error(request, "Import expired — upload the CSV again.")
        return redirect("ui:import_page")
    ok, bad, _, error = _validate_import(kind, raw)
    if error or not ok:
        messages.error(request, f"Import refused: {error or 'no valid rows'}.")
        return redirect("ui:import_page")
    path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".csv", delete=False) as fh:
            fh.write(raw)
            path = fh.name
        call_command(command, path, "--confirm", stdout=io.StringIO())
    except CommandError as exc:  # published-guard refusal lands here, never a 500
        messages.error(request, f"Import refused: {exc}")
        return redirect("ui:import_page")
    finally:
        if path and os.path.exists(path):
            os.remove(path)
    audit("import_apply", kind, f"{len(ok)} rows", f"wrote {len(ok)} {kind}, skipped {len(bad)} rejected")
    messages.success(request, f"Imported {len(ok)} {kind} ({len(bad)} rows rejected).")
    return redirect("ui:rooms" if kind == "rooms" else "ui:sessions")


# --- P21: flag-from-placement → ChangeRequest queue --------------------------

FLAG_REASONS = (
    ("wrong_room", "Wrong room"),
    ("too_early", "Too early"),
    ("clash_suspect", "Suspected clash"),
    ("other", "Other"),
)


def _flag_placements() -> tuple:
    """Latest published snapshot as flaggable rows (read-only; never edited here)."""
    label, saved = _saved_assignments()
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
    text = str(value or "").strip()
    return DAY_NAMES[int(text)] if text.isdigit() and 0 <= int(text) <= 6 else ""


def _flag_context(request, form) -> dict:
    data = {key: form.get(key, "") for key in
            ("session", "day", "start", "room", "teacher", "duration", "reason", "comment")}
    return {"form": data, "day_name": _day_name(data["day"]), "reasons": FLAG_REASONS,
            "can_write": _can_write(request)}


def request_new(request):
    """GET-only flag form, prefilled from ?session=&day=&start=&room=&teacher=&duration=. Read-only."""
    return render(request, "request_form.html", _flag_context(request, request.GET))


def _request_errors(form) -> list:
    """Single validation path for flag submits (prefill never validates — it only echoes)."""
    errors = []
    if not (form.get("teacher") or "").strip():
        errors.append("teacher is required")
    if _day_name(form.get("day")) == "":
        errors.append("day must be 0-6")
    if _minutes(form.get("start", "")) is None:
        errors.append("start must be HH:MM")
    duration = (form.get("duration") or "").strip()
    try:
        if duration and int(duration) <= 0:
            errors.append("duration must be a positive number")
    except (TypeError, ValueError):
        errors.append("duration must be a number")
    if form.get("reason") not in dict(FLAG_REASONS):
        errors.append("reason must be wrong_room, too_early, clash_suspect or other")
    return errors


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
    kind, comment = form.get("reason"), (form.get("comment") or "").strip()
    session = (form.get("session") or "").strip()
    reason = f"{session} [{kind}]" if session else kind
    if comment:
        reason = f"{reason}: {comment}"
    duration = (form.get("duration") or "").strip()
    change = ChangeRequest.objects.create(
        teacher=form.get("teacher").strip(),
        proposed_day=int(form.get("day")),
        proposed_start=form.get("start").strip(),
        proposed_duration=int(duration) if duration else None,
        proposed_room=(form.get("room") or "").strip() or None,
        reason=reason,
    )
    audit("create", "ChangeRequest", change.pk, f"flag {session or change.pk} by {change.teacher}")
    _maybe_notify(request, "NOTIFY_ON_REQUEST",
                  lambda to: notify_request_waiting(change.pk, change.teacher, to))
    messages.success(request, f"Flag recorded — request {change.pk} is in the queue.")
    return redirect("ui:requests")


# --- P36: disruption history page (/ui/disruptions/) --------------------------

def _published_or_latest_draft():
    """Return the published version, or the most recent draft if none published."""
    published = TimetableVersion.objects.filter(state="published").order_by("-id").first()
    if published:
        return published
    return TimetableVersion.objects.filter(state="draft").order_by("-id").first()


def disruptions_page(request):
    """GET-only: list DisruptionEvent rows for the published version (or latest draft)."""
    version = _published_or_latest_draft()
    if version is None:
        return render(request, "disruptions.html", {"version": None, "events": [],
                                                   "can_write": _can_write(request)})
    events = list(version.disruption_events.all())
    return render(request, "disruptions.html", {"version": version, "events": events,
                                               "can_write": _can_write(request)})


# --- P44: teacher "my timetable" (/ui/my/) -----------------------------------

def _teacher_names(user) -> list:
    """Caller-owned teacher names in P42 match order: linked AppUser.name, then auth username."""
    try:
        linked = (AppUser.for_user(user).name or "").strip()  # None-safe: anonymous raises, caught below
    except Exception:
        linked = ""
    try:
        username = (user.get_username() if hasattr(user, "get_username") else "") or ""
    except Exception:
        username = ""
    return list(dict.fromkeys(name for name in (linked, username) if name))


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
                             "end": a.end, "room": a.room_id, "course": session.course})
                grid_rows.append({"session_id": a.session_id, "day": a.day, "start": a.start,
                                  "end": a.end, "room_id": a.room_id,
                                  "substitute_teacher": a.substitute_teacher})
    grid = None
    if grid_rows:
        room_types = {r.code: r.type for r in Room.objects.all()}
        grid = build_weekgrid(grid_rows, courses, room_types)
    return render(request, "my_timetable.html", {"can_write": _can_write(request), "version": version,
                                                "rows": rows, "grid": grid,
                                                "teacher_name": names[0] if names else ""})


def _only_teacher(rows: list, teacher) -> list:
    """Per-teacher slice of published rows (?teacher=); empty teacher = whole term."""
    if not (teacher or "").strip():
        return rows
    owners = {s.code: (s.teacher or "") for s in Session.objects.all()}
    return [row for row in rows if owners.get(row.get("session_id", row.get("session", ""))) == teacher.strip()]


# --- P40: first-run setup wizard (/setup/) -----------------------------------

INSECURE_SCAFFOLD_KEY = "django-insecure-scaffold-only-change-me"


def _secret_posture() -> list:
    """Read-only secret posture: booleans + counts only, key VALUE never in context."""
    key = dj_settings.SECRET_KEY or ""
    from_env = bool(os.environ.get("DJANGO_SECRET_KEY"))
    return [
        {"label": "DEBUG mode", "ok": not dj_settings.DEBUG, "detail":
         "off (production)" if not dj_settings.DEBUG else "on (development — switch off for pilot)"},
        {"label": "Secret key source", "ok": from_env and key != INSECURE_SCAFFOLD_KEY, "detail":
         "environment variable" if from_env else "insecure scaffold default — set DJANGO_SECRET_KEY"},
        {"label": "Secret key strength", "ok": len(key) >= 32, "detail":
         f"{len(key)} chars (value never shown)"},
        {"label": "Allowed hosts", "ok": bool(dj_settings.ALLOWED_HOSTS), "detail":
         ", ".join(dj_settings.ALLOWED_HOSTS) or "empty — set DJANGO_ALLOWED_HOSTS"},
    ]


def setup_wizard(request):
    """First-run wizard, one page + plain POST; only while no superuser exists (GET redirects to login once set up)."""
    if request.method not in ("GET", "POST"):
        return HttpResponseNotAllowed(["GET", "POST"])
    if User.objects.filter(is_superuser=True).exists():
        if request.method == "GET":
            return redirect("login")
        return render(request, "setup.html", {"posture": _secret_posture(), "already_setup": True})
    if request.method == "POST":
        form = UserCreationForm(request.POST)
        if form.is_valid():
            admin = form.save(commit=False)
            admin.is_superuser = True
            admin.is_staff = True
            admin.save()
            audit("create", "User", admin.pk, f"setup wizard created admin {admin.username}")
            return render(request, "setup.html", {"posture": _secret_posture(), "created": admin.username})
    else:
        form = UserCreationForm()
    return render(request, "setup.html", {"posture": _secret_posture(), "form": form})


# --- P46: notification preferences (/ui/notifications/) ----------------------

def notifications_page(request):
    """Toggles (read-only) + own email edit + test send. No new model: the
    address is the current User's own email field (self-service)."""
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
        else:
            request.user.email = (request.POST.get("email") or "").strip()
            request.user.save(update_fields=["email"])
            audit("update", "User", request.user.pk, "notification email updated")
            messages.success(request, "Notification email saved.")
        return redirect("ui:notifications")
    email = ""
    if getattr(request.user, "is_authenticated", False):
        email = getattr(request.user, "email", "") or ""
    return render(request, "notifications.html", {
        "can_write": _can_write(request),
        "toggles": [(name, label, _notify_on(name)) for name, label in NOTIFY_TOGGLES],
        "email": email, "smtp_configured": _smtp_configured(),
    })
