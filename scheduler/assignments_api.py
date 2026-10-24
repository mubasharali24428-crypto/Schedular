"""A1 — solve the DB state and store the result (S11 backlog: assignments were
never persisted, so exports could only ever come from a live solve).

One implementation, two callers: the publish view (A3) stores the snapshot a
user publishes, and `seed_mock` stores one for its demo published version —
both through `solve_and_store()`, so a published version always carries the
rows it was published with.

Phase 1 additions:
- P1.2: `store_assignments` refuses published versions (defense in depth —
  solve_and_store already did; now no snapshot writer can be pointed at one).
- P1.8: every `solve_and_store` run records a SolveRun telemetry row: engine,
  input shape + hash, weights, runtime, result counts, ortools version.
"""
from __future__ import annotations

import hashlib
import json
import time

from scheduler.models import Room, Session
from scheduler.models_assignments import (
    Assignment, SnapshotVersionConflict, locked_assignment_versions,
)
from scheduler.models_dept import sessions_for
from scheduler.models_publish import SolveRun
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


def store_assignments(version: TimetableVersion, rows: list, *, expected_updated_at=None) -> int:
    """Replace `version`'s stored rows atomically (delete + create, never stack).

    One writer for every snapshot path: publish (via `solve_and_store`) and the
    disruption-repair draft (R3 `reschedule_api.apply`). Returns the row count.

    P1.2: refuses a published version outright. Every legitimate snapshot write
    targets a draft; if a future caller reaches here with a published row, that
    is a bug to surface loudly, not a mutation to perform.
    """
    if version.state == "published":
        raise ValueError(
            f"version {version.pk} is published - published snapshots are immutable (D2)")
    using = version._state.db or "default"
    with locked_assignment_versions([version.pk], using) as locked:
        if expected_updated_at is not None and locked[0].updated_at.isoformat() != expected_updated_at:
            raise SnapshotVersionConflict("draft changed while solving; reload before publishing")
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
        version.refresh_from_db(fields=["updated_at"])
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


def _record_solve_run(version: TimetableVersion, department: str | None,
                      request: dict, result: dict, runtime_ms: int,
                      *, status: str | None = None, error: Exception | None = None) -> None:
    """One SolveRun row per solve (P1.8). Best-effort: telemetry must never
    break the solve it observed, but its inputs are recorded faithfully enough
    to reproduce the run (input hash + weights + engine + ortools version)."""
    from solver.engine import _resolve

    engine = _resolve(None)
    solver_version = ""
    if engine == "cpsat":
        try:
            from importlib.metadata import version as _metadata_version
            solver_version = _metadata_version("ortools")
        except Exception:  # noqa: BLE001 — a missing distribution is telemetry loss, not a failure
            solver_version = ""
    score = result.get("score")
    try:
        SolveRun.objects.create(
            version=version, department=department, engine=engine,
            status=status or ("solved" if result.get("assignments") else "infeasible"),
            placed=len(result.get("assignments", [])),
            conflicts=len(result.get("conflicts", [])),
            score=(float(score)
                   if isinstance(score, (int, float)) and not isinstance(score, bool) else None),
            session_count=len(request.get("sessions", [])),
            room_count=len(request.get("rooms", [])),
            weights=(version.weights if isinstance(version.weights, dict) else None),
            input_hash=hashlib.sha256(
                json.dumps(request, sort_keys=True, default=str).encode()).hexdigest(),
            runtime_ms=max(runtime_ms, 0),
            solver_version=solver_version,
            error=str(error)[:500] if error is not None else "",
        )
    except Exception:  # noqa: BLE001 — observability is best-effort, never fatal
        pass


def solve_and_store(version: TimetableVersion, department: str | None = None,
                    *, expected_updated_at=None) -> tuple[int, int]:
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

    P1.8: every run is recorded as a SolveRun telemetry row — "solved",
    "infeasible", and (audit fix) "error" when the solver itself raises, so a
    crashed solve is visible in telemetry rather than only as a 500.
    """
    if version.state != "draft":
        raise ValueError(f"version {version.pk} is {version.state}, not draft - published versions are never mutated (D2)")
    current = TimetableVersion.objects.get(pk=version.pk)
    if current.state != "draft":
        raise SnapshotVersionConflict(f"version {version.pk} is {current.state}, not draft")
    expected_revision = expected_updated_at or current.updated_at.isoformat()
    from solver.engine import solve_current  # local import: solver is heavy, UI must load without it
    from solver.scope import for_department

    previous = home_weight()
    set_home_strength(resolve_home_strength(version))
    started = time.perf_counter()
    request: dict = {}
    try:
        try:
            if department is None:
                request = solver_request_from_db()
                result = solve_current(request)
            else:
                request = solver_request_from_db(department)
                section_depts = dict(Section.objects.values_list("code", "department"))
                scoped, _ = for_department(request, department, section_depts)
                request = scoped
                result = solve_current(scoped)
        except Exception as exc:
            # Audit (P1.8): a solver crash still leaves telemetry. Re-raise
            # after recording — the caller's error handling is unchanged.
            _record_solve_run(version, department, request,
                              {"assignments": [], "conflicts": []},
                              round((time.perf_counter() - started) * 1000),
                              status="error", error=exc)
            raise
        if department is None:
            store_assignments(version, result["assignments"], expected_updated_at=expected_revision)
        else:
            dept_sessions = {s["id"] for s in request["sessions"]}
            with locked_assignment_versions([version.pk], version._state.db or "default") as locked:
                if locked[0].updated_at.isoformat() != expected_revision:
                    raise SnapshotVersionConflict("draft changed while solving; reload before publishing")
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
                version.refresh_from_db(fields=["updated_at"])
    finally:
        set_home_strength(previous)
    runtime_ms = round((time.perf_counter() - started) * 1000)
    _record_solve_run(version, department, request, result, runtime_ms)
    return len(result["assignments"]), len(result["conflicts"])
