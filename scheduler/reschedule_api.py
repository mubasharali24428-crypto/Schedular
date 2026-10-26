"""A1 S11-R3 — disruption repair against the published snapshot (decisions D1/D2).

One implementation, two callers (this API and the R4 view): read the published
version's stored assignments, run A2's `plan_reschedule`, and — on `apply` — persist
the repaired rows under a brand-new DRAFT `TimetableVersion`. Published/archived rows
are never touched (they export exactly what was published); publishing the repaired
draft follows the normal supersede flow.

Events are sorted deterministically before planning (spec §2.1). Audit logging and
UI messages belong to the caller, where the request context lives. `apply` never
publishes: a draft is reviewable, and publishing stays the guarded step (D2).
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from scheduler.assignments_api import solver_request_from_db, store_assignments
from scheduler.models import Session
from scheduler.models_assignments import DisruptionEvent
from scheduler.models_power import TeacherSkill
from scheduler.models_version import TimetableVersion
from solver.reschedule import plan_reschedule
from solver.types import normalize_session


class RescheduleError(Exception):
    """The repair flow cannot run (e.g. nothing is published yet)."""


def published_version(semester: str | None = None, department: str | None = None) -> TimetableVersion | None:
    """The published version to repair.

    No args = today's global-latest behavior (raises when nothing is published).
    Scoped = that (semester, department)'s published version, or None when the
    term has none yet — dual-published terms resolve per dept (P30).
    """
    if semester is None and department is None:
        version = TimetableVersion.objects.filter(state="published").order_by("-id").first()
        if version is None:
            raise RescheduleError("no published version to repair - publish a draft first")
        return version
    query = TimetableVersion.objects.filter(state="published")
    if semester is not None:
        query = query.filter(semester=semester)
    if department is not None:
        query = query.filter(department=department)
    return query.order_by("-id").first()


def _event_sort_key(event):
    if not isinstance(event, dict):
        return ("~", "", "", -1, "")  # sorts last; the plan gate rejects it next
    day = event.get("day")
    if day is None:
        week = event.get("days") or []
        day = week[0] if week else None
    session = event.get("session")
    return (
        str(event.get("kind") or ""),
        str(event.get("room") or ""),
        str(event.get("teacher") or ""),
        day if isinstance(day, int) and not isinstance(day, bool) else -1,
        str(session.get("id") or "") if isinstance(session, dict) else "",
    )


def _snapshot(version: TimetableVersion) -> list[dict]:
    """Stored snapshot rows in the frozen assignment shape (Meta order, stable)."""
    return [
        {
            "session_id": row.session_id,
            "day": row.day,
            "start": row.start,
            "end": row.end,
            "room_id": row.room_id,
            "part_index": row.part_index,
            "substitute_teacher": row.substitute_teacher,
        }
        for row in version.assignments.all()
    ]


def preview(events: list, *, department: str | None = None) -> dict:
    """Repair plan for the published snapshot — writes NOTHING.

    `department` scopes which faculty's snapshot is repaired; without it the
    caller plans against whichever department published last, which is how a CSE
    HOD used to read (and mint drafts against) a MECH snapshot.
    """
    return _plan(events, published_version(department=department))


def apply(events: list, created_by: str = "admin", substitutes: dict | None = None,
          *, department: str | None = None) -> tuple[TimetableVersion, dict]:
    """Persist the repair as a NEW draft version; returns `(draft, stats)`.

    Conflicts never block `apply` — a draft is reviewable and publishing stays the
    guarded step — but this function never publishes and never mutates published rows.

    P3 (3.2): `substitutes` maps session_id -> chosen substitute teacher. Every
    name must hold the qualification for that session's course (TeacherSkill)
    BEFORE the planner runs — the solver records what it is told, it never
    checks skills. Qualified substitutes cover their block IN PLACE (no move).
    """
    version = published_version(department=department)
    events = _attach_substitutes(events, substitutes, version)
    plan = _plan(events, version)
    # The extra class is a new catalogue session, not just an assignment code.
    # Preview remains pure; applying saves the input, draft and history together.
    with transaction.atomic():
        for event in events:
            if event["kind"] != "extra_class":
                continue
            payload = normalize_session(event["session"])
            session = Session(
                code=payload["id"], course=payload["course"],
                duration_min=payload["duration_min"], is_merged=payload["is_merged"],
                section_ids=payload["section_ids"], combined_strength=payload["combined_strength"],
                teacher=payload.get("teacher_id") or None,
                required_room_type=payload.get("required_room_type"),
                windows_group=payload.get("windows_group"), dept=version.department,
                required_features=payload.get("required_features", []),
            )
            try:
                session.full_clean(validate_unique=False)
            except ValidationError as exc:
                raise RescheduleError(f"extra class {session.code!r} is invalid: {exc}") from None
            try:
                with transaction.atomic():
                    session.save(force_insert=True)
            except IntegrityError:
                raise RescheduleError(
                    f"extra class session code {session.code!r} already exists; reload before retrying"
                ) from None
        draft = TimetableVersion.objects.create(
            semester=version.semester, department=version.department, state="draft",
            engine=version.engine, weights=version.weights,
        )
        store_assignments(draft, plan["assignments"])
        _record_disruption_events(draft, events, plan, created_by)
    return draft, plan["stats"]


def _attach_substitutes(events: list, substitutes: dict | None, version: TimetableVersion) -> list:
    """Qualification-gate and attach chosen substitutes to their events (3.2).

    A substitute belongs to exactly one `instructor_absent` event: the one whose
    teacher matches the session's teacher AND whose day matches the block's
    stored day — attaching one to the wrong (teacher, day) event would fail the
    planner's own validation, so the grouping happens here where the snapshot
    is readable. Unknown sessions and unqualified names are refused before
    anything is written.
    """
    if not isinstance(events, list):
        return events  # the solver shape gate supplies the consistent error
    supplied = dict(substitutes or {})
    for event in events:
        if isinstance(event, dict) and event.get("kind") == "instructor_absent":
            embedded = event.get("substitutes") or {}
            if not isinstance(embedded, dict):
                raise RescheduleError("substitutes must map session IDs to teacher names")
            for sid, name in embedded.items():
                if sid in supplied and supplied[sid] != name:
                    raise RescheduleError(f"conflicting substitutes for {sid}")
                supplied[sid] = name
    if any(not isinstance(sid, str) or not isinstance(name, str) for sid, name in supplied.items()):
        raise RescheduleError("substitutes must map session IDs to teacher names")
    cleaned = {sid: name.strip() for sid, name in supplied.items()}
    cleaned = {sid: name for sid, name in cleaned.items() if name}
    if not cleaned:
        return events
    snapshot = list(version.assignments.all())
    missing = sorted(sid for sid in cleaned if sid not in {row.session_id for row in snapshot})
    if missing:
        raise RescheduleError(f"substitute named for unknown or unplaced session(s): {missing}")
    teacher_of = dict(Session.objects.filter(code__in=cleaned).values_list("code", "teacher"))
    courses = dict(Session.objects.filter(code__in=cleaned).values_list("code", "course"))
    skills = set(TeacherSkill.objects.filter(
        course__in=[c for c in courses.values() if c]).values_list("teacher", "course"))
    unqualified = sorted(
        sid for sid, name in cleaned.items()
        if (name, courses.get(sid)) not in skills
    )
    if unqualified:
        raise RescheduleError(
            "substitute not qualified for the course: "
            + ", ".join(f"{cleaned[sid]} (session {sid}, {courses.get(sid)})" for sid in unqualified)
        )
    attached = []
    matched = set()
    for event in events:
        if isinstance(event, dict) and event.get("kind") == "instructor_absent":
            chosen = {row.session_id: cleaned[row.session_id] for row in snapshot
                      if row.session_id in cleaned and row.day == event.get("day")
                      and (row.substitute_teacher or teacher_of.get(row.session_id)) == event.get("teacher")}
            if chosen:
                event = {**event, "substitutes": chosen}
                matched.update(chosen)
        attached.append(event)
    if set(cleaned) - matched:
        raise RescheduleError(f"substitute does not match an absent block: {sorted(set(cleaned) - matched)}")
    return attached


def _record_disruption_events(draft: TimetableVersion, events: list, plan: dict, created_by: str) -> None:
    """Create DisruptionEvent rows from the repair plan's events and changes."""
    changes_by_session: dict[str, dict] = {}
    for change in plan.get("changes", []):
        changes_by_session.setdefault(change["session_id"], []).append(change)

    affected_sessions = list(changes_by_session.keys())
    substitute_map = {}
    for row in plan.get("assignments", []):
        sub = row.get("substitute_teacher")
        if sub:
            substitute_map[row["session_id"]] = sub

    absent_ids = sorted({  # P38: N absent teachers collapse to ONE bulk row
        event["teacher"] for event in events
        if isinstance(event, dict) and event.get("kind") == "instructor_absent" and event.get("teacher")
    })
    if absent_ids:
        DisruptionEvent.objects.create(
            version=draft,
            event_type="teacher_absent_bulk" if len(absent_ids) > 1 else "teacher_absent",
            scope={"teacher_ids": absent_ids},
            affected_sessions=affected_sessions,
            substitute_map=substitute_map,
            created_by=created_by[:64],
        )

    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get("kind")
        if kind == "instructor_absent":
            continue  # collapsed into the single row above
        if kind not in ("room_unavailable", "equipment_failure", "extra_class"):
            continue
        if kind in ("room_unavailable", "equipment_failure"):
            event_type = "room_closed"
            week = event.get("days") if isinstance(event.get("days"), list) else [event.get("day")]
            scope = {"room_ids": [event["room"]], "days": sorted(week)}
        elif kind == "extra_class":  # P1.5: its own event type, not a mislabeled absence
            session = event.get("session") or {}
            event_type = "extra_class"
            scope = {"session_ids": [session.get("id", "")],
                     "teacher_ids": [session.get("teacher_id", "")]}
        else:
            continue

        DisruptionEvent.objects.create(
            version=draft,
            event_type=event_type,
            scope=scope,
            affected_sessions=affected_sessions,
            substitute_map=substitute_map,
            created_by=created_by[:64],
        )


def _plan(events: list, version: TimetableVersion) -> dict:
    ordered = sorted(events, key=_event_sort_key) if isinstance(events, list) else events
    return plan_reschedule(solver_request_from_db(), _snapshot(version), ordered)


# AI TOOL SPECS

def get_ai_tool_specs() -> dict:
    """Get AI tool specifications for the UI."""
    from ai.tools import TOOLS
    
    return {
        "tools": {
            name: {
                "kind": spec["kind"],
                "summary": spec["summary"],
                "writes_timetable": spec["writes_timetable"],
                "args": spec["args"],
            }
            for name, spec in TOOLS.items()
        }
    }
