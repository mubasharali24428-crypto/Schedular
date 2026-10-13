"""A1 — solve the DB state and store the result (S11 backlog: assignments were
never persisted, so exports could only ever come from a live solve).

One implementation, two callers: the publish view (A3) stores the snapshot a
user publishes, and `seed_mock` stores one for its demo published version —
both through `solve_and_store()`, so a published version always carries the
rows it was published with.
"""
from __future__ import annotations

from django.db import transaction

from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_dept import sessions_for
from scheduler.models_section import Section
from scheduler.models_version import DEFAULT_WEIGHTS, TimetableVersion
from solver.soft import home_weight, set_home_strength


def solver_request_from_db(department: str | None = None) -> dict:
    """ORM rows into the frozen solver payload (the A2->A1 wiring).

    department=None (default) = whole DB, exactly as before — every caller
    keeps the default, so no call-site changes. A department scopes SESSIONS
    only (via models_dept.sessions_for); rooms stay shared cross-faculty per
    the domain rules. P24's scoped builder consumes this seam.
    """
    session_rows = Session.objects.all() if department is None else sessions_for(department)
    rooms = [
        {"id": room.code, "erp_id": room.erp_id, "capacity": room.capacity, "type": room.type,
         "home_dept": room.home_dept, "windows": [w.to_contract() for w in room.window_rows.all()]}
        for room in Room.objects.all()
    ]
    sessions = [
        {"id": s.code, "course": s.course, "duration_min": s.duration_min, "is_merged": s.is_merged,
         "section_ids": list(s.section_ids or []), "combined_strength": s.combined_strength,
         "teacher_id": s.teacher,
         "required_room_type": s.required_room_type, "windows_group": s.windows_group,
         "dept": s.dept}
        for s in session_rows
    ]
    return {"sessions": sessions, "rooms": rooms, "change_requests": []}


def store_assignments(version: TimetableVersion, rows: list) -> int:
    """Replace `version`'s stored rows atomically (delete + create, never stack).

    One writer for every snapshot path: publish (via `solve_and_store`) and the
    disruption-repair draft (R3 `reschedule_api.apply`). Returns the row count.
    """
    with transaction.atomic():
        Assignment.objects.filter(version=version).delete()
        Assignment.objects.bulk_create(
            Assignment(
                version=version,
                session_id=row["session_id"],
                day=row["day"],
                start=row["start"],
                end=row["end"],
                room_id=row["room_id"],
                part_index=row.get("part_index"),
                substitute_teacher=None,  # D1 phase 2: solver emits no substitutes yet (P34 wires it)
            )
            for row in rows
        )
    return len(rows)


def resolve_home_strength(version: TimetableVersion) -> float:
    """Version weights -> home strength. None/invalid -> default, never raises.

    Fail-safe by design: bad data falls back to the pinned default and is only
    documented here — solve_and_store writes assignments, never notes, so there
    is no note channel (validation UI + surfacing = a later session, backlog).
    """
    default = float(DEFAULT_WEIGHTS["home_strength"])
    weights = getattr(version, "weights", None)
    if not isinstance(weights, dict):
        return default
    value = weights.get("home_strength", default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return float(value) if 0.0 <= value <= 4.0 else default


def solve_and_store(version: TimetableVersion, department: str | None = None) -> tuple[int, int]:
    """Solve the current DB state and store the assignments under `version`.

    Replaces the version's rows atomically, so re-publishing never stacks
    duplicates on the unique constraint. Returns (placed, conflicts).

    P26: the version's weights profile drives the single solve call (None =
    pinned default, byte-identical to before); the global is restored after,
    so no strength leaks into later solves. solve() signature untouched.

    P30: `department` scopes the refresh to one dept — the solve sees only
    that dept's sessions (P23 seam + P24 scope) and only that dept's stored
    rows are replaced; other depts' rows under the same version are preserved.
    None (default) = whole-DB re-solve, byte-identical to before. Published
    versions are never mutated (D2): refresh raises unless state == draft.
    """
    if version.state != "draft":
        raise ValueError(f"version {version.pk} is {version.state}, not draft - published versions are never mutated (D2)")
    from solver.engine import solve_current  # local import: solver is heavy, UI must load without it
    from solver.scope import for_department

    previous = home_weight()
    set_home_strength(resolve_home_strength(version))
    try:
        if department is None:
            result = solve_current(solver_request_from_db())
            store_assignments(version, result["assignments"])
        else:
            request = solver_request_from_db(department)
            section_depts = dict(Section.objects.values_list("code", "department"))
            scoped, _ = for_department(request, department, section_depts)
            result = solve_current(scoped)
            dept_sessions = {s["id"] for s in scoped["sessions"]}
            with transaction.atomic():
                Assignment.objects.filter(version=version, session_id__in=dept_sessions).delete()
                Assignment.objects.bulk_create(
                    Assignment(
                        version=version,
                        session_id=row["session_id"],
                        day=row["day"],
                        start=row["start"],
                        end=row["end"],
                        room_id=row["room_id"],
                        part_index=row.get("part_index"),
                        substitute_teacher=None,  # D1 phase 2: solver emits no substitutes yet (P34 wires it)
                    )
                    for row in result["assignments"]
                )
    finally:
        set_home_strength(previous)
    return len(result["assignments"]), len(result["conflicts"])
