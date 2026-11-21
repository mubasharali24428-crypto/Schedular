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
from scheduler.models_power import TeacherAvailability
from scheduler.models_publish import SolveRun
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion
from solver.soft import (
    BUFFER_DEFAULT, BUFFER_KEY, DAILY_CAP_DEFAULT, DAILY_CAP_KEY, DAILY_CAP_MAX,
    WEIGHT_DEFAULTS, runtime_weights, set_weights,
)


def _availability_windows() -> dict:
    """Teacher name -> {"prefer": [...], "avoid": [...]} in the solver window
    shape (3.9). One query, grouped here — the solver sees prefs as
    additive-optional session fields and costs nothing when they are absent."""
    prefs: dict = {}
    for row in TeacherAvailability.objects.all():
        prefs.setdefault(row.teacher, {"prefer": [], "avoid": []})[row.kind].append(
            {"day": row.day, "start": row.start, "end": row.end})
    return prefs


def solver_request_from_db(department: str | None = None) -> dict:
    """ORM rows into the frozen solver payload (the A2->A1 wiring).

    department=None (default) = whole DB, exactly as before — every caller
    keeps the default, so no call-site changes. A department scopes SESSIONS
    only (via models_dept.sessions_for); rooms stay shared cross-faculty per
    the domain rules. P24's scoped builder consumes this seam.

    Phase 3: rooms carry `features` and sessions `required_features` (3.7 hard
    match) plus the owning teacher's availability windows (3.9 soft costs) —
    all additive-optional, absent => no constraint, exactly like
    required_room_type before them.
    """
    session_rows = Session.objects.all() if department is None else sessions_for(department)
    prefs = _availability_windows()
    # The solver contract has exactly two schedulable room types (theory/lab).
    # The registry also allows `meeting` rooms for non-teaching bookings; those
    # must not reach the solve payload, or one meeting room turns every solve
    # into ContractError ("type 'meeting' must be one of ...").
    rooms = [
        {"id": room.code, "erp_id": room.erp_id, "capacity": room.capacity, "type": room.type,
         "home_dept": room.home_dept, "features": list(room.features or []),
         "windows": [w.to_contract() for w in room.window_rows.all()]}
        for room in Room.objects.exclude(type="meeting")
    ]
    sessions = [
        {"id": s.code, "course": s.course, "duration_min": s.duration_min, "is_merged": s.is_merged,
         "section_ids": list(s.section_ids or []), "combined_strength": s.combined_strength,
         "teacher_id": s.teacher,
         "required_room_type": s.required_room_type, "windows_group": s.windows_group,
         "required_features": list(s.required_features or []),
         "dept": s.dept,
         "prefer": (prefs.get(s.teacher) or {}).get("prefer", []),
         "avoid": (prefs.get(s.teacher) or {}).get("avoid", [])}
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
                # 3.2: the repair plan emits substitute_teacher for blocks a
                # chosen substitute covers in place; from-scratch solves never
                # set it. Persist what the plan says instead of forcing None.
                substitute_teacher=row.get("substitute_teacher"),
            )
            for row in rows
        )
        version.refresh_from_db(fields=["updated_at"])
    return len(rows)


def resolve_weights(version: TimetableVersion) -> dict:
    """Version weights -> the full validated solver weight dict.

    Fail-safe per key, same spirit as the old resolve_home_strength: bad or
    missing data falls back to the pinned default (3.4/3.5 terms default OFF
    except home/gap, which were always on), so a typo'd profile can never
    crash a solve — it just solves with the documented defaults.
    """
    weights = getattr(version, "weights", None)
    raw = weights if isinstance(weights, dict) else {}
    resolved = dict(WEIGHT_DEFAULTS)
    resolved[BUFFER_KEY] = BUFFER_DEFAULT
    resolved[DAILY_CAP_KEY] = DAILY_CAP_DEFAULT
    for key, default in resolved.items():
        value = raw.get(key, default)
        if key == BUFFER_KEY:
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 120:
                continue
            resolved[key] = value
            continue
        if key == DAILY_CAP_KEY:
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= DAILY_CAP_MAX:
                continue
            resolved[key] = value
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if 0.0 <= value <= 4.0:
            resolved[key] = float(value)
    return resolved


def resolve_home_strength(version: TimetableVersion) -> float:
    """Version weights -> home strength. None/invalid -> default, never raises.

    Kept as the P25/P26 seam callers know; the phase-3 surface resolves every
    key through resolve_weights, and this delegates to it so the two answers
    cannot drift.
    """
    return resolve_weights(version)["home_strength"]


def _record_solve_run(version: TimetableVersion, department: str | None,
                      request: dict, result: dict, runtime_ms: int,
                      *, status: str | None = None, error: Exception | None = None,
                      engine: str | None = None) -> None:
    """One SolveRun row per solve (P1.8). Best-effort: telemetry must never
    break the solve it observed, but its inputs are recorded faithfully enough
    to reproduce the run (input hash + weights + engine + ortools version)."""
    from solver.engine import _resolve

    engine = _resolve(engine)  # 5.6: the version's explicit choice, else env default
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


def _scope_session_ids(version: TimetableVersion, scope: dict, request: dict,
                       section_depts: dict) -> set:
    """Intersect the scope's filters into one target session-id set (3.6).

    department  -> sessions touching that dept (P23/P24 seam)
    room_type   -> sessions demanding that room type
    day         -> sessions the draft currently places on that day
    Multiple keys AND together; an empty result is the caller's problem
    (raised there, with the scope in the message).
    """
    from solver.scope import for_department

    ids: set | None = None

    def narrow(candidate: set) -> None:
        nonlocal ids
        ids = candidate if ids is None else (ids & candidate)

    dept = scope.get("department")
    if dept:
        scoped, _ = for_department(request, dept, section_depts)
        narrow({s["id"] for s in scoped["sessions"]})
    room_type = scope.get("room_type")
    if room_type:
        narrow({s["id"] for s in request["sessions"] if s.get("required_room_type") == room_type})
    day = scope.get("day")
    if day is not None:
        narrow(set(version.assignments.filter(day=day).values_list("session_id", flat=True)))
    return ids or set()


def solve_and_store(version: TimetableVersion, department: str | None = None,
                    *, expected_updated_at=None, scope: dict | None = None,
                    fixed_assignments: list | None = None,
                    target_session_ids: set | None = None) -> tuple[int, int]:
    """Solve the current DB state and store the assignments under `version`.

    Replaces the version's rows atomically, so re-publishing never stacks
    duplicates on the unique constraint. Returns (placed, conflicts).

    P26: the version's weights profile drives the single solve call (None =
    pinned default, byte-identical to before); the runtime weight dict is
    restored after, so no strength leaks into later solves. solve() signature
    untouched.

    P30: `department` scopes the refresh to one dept — the solve sees only
    that dept's sessions (P23 seam + P24 scope) and only that dept's stored
    rows are replaced; other depts' rows under the same version are preserved.
    None (default) = whole-DB re-solve, byte-identical to before. Published
    versions are never mutated (D2): refresh raises unless state == draft.

    P3 (3.6): `scope` generalizes the same semantics to any subset —
    {"department": d, "room_type": t, "day": n} ANDed together (a department
    alone is what the legacy kwarg already did). Only the targeted sessions'
    rows are replaced, so a partial re-solve cannot disturb the rest of the
    draft. Untouched rows are fixed reservations supplied to both engines,
    including their effective teacher and sections.

    Split publish (2026-10-30): `target_session_ids` replaces the scope-derived
    target set outright, and `fixed_assignments` replaces the reservations
    derived from this draft's own untouched rows. Both default to None =
    today's behaviour. They exist because a department-scoped publish reserves
    the OTHER departments' live rows, which are not rows of this version at
    all (`services.publish_version(..., department_scoped=True)`); the frozen
    `fixed_assignments` key is the same one the engines already honour, so no
    solver contract changes.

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
    version.weights = current.weights
    from solver.engine import solve_current  # local import: solver is heavy, UI must load without it

    if scope is not None and not isinstance(scope, dict):
        raise ValueError("scope must be a dict of {department, room_type, day}")
    if fixed_assignments is not None and target_session_ids is None and department is None and not scope:
        raise ValueError("fixed_assignments needs a scope, a department or target_session_ids")
    full_solve = department is None and not scope and target_session_ids is None

    # 5.6: a persisted version's explicit engine wins over the environment.
    from solver.engine import _resolve
    engine_choice = _resolve(getattr(current, "engine", None) or None)

    previous = runtime_weights()
    set_weights(resolve_weights(current))
    started = time.perf_counter()
    request: dict = {}
    try:
        try:
            if full_solve:
                request = solver_request_from_db()
                result = solve_current(request, engine_choice)
            else:
                effective = {"department": department} if department is not None else dict(scope or {})
                effective = {key: value for key, value in effective.items() if value is not None}
                request = solver_request_from_db()
                section_depts = dict(Section.objects.values_list("code", "department"))
                if target_session_ids is not None:
                    target_ids = set(target_session_ids)
                else:
                    target_ids = _scope_session_ids(version, effective, request, section_depts)
                if not target_ids:
                    raise ValueError(f"scope {effective} matched no sessions")
                if fixed_assignments is not None:
                    # The caller owns the reservation set (it may span other
                    # versions/snapshots); this draft's own rows are still
                    # replaced, and only for the targeted sessions.
                    fixed = list(fixed_assignments)
                else:
                    index = {s["id"]: s for s in request["sessions"]}
                    fixed = []
                    for row in version.assignments.exclude(session_id__in=target_ids):
                        session = index.get(row.session_id)
                        if session is None:
                            raise ValueError(f"preserved assignment references unknown session {row.session_id!r}")
                        fixed.append({"day": row.day, "start": row.start, "end": row.end,
                                      "room_id": row.room_id,
                                      "teacher_id": row.substitute_teacher or session.get("teacher_id"),
                                      "section_ids": session["section_ids"]})
                request = {**request, "sessions": [s for s in request["sessions"] if s["id"] in target_ids],
                           "fixed_assignments": fixed}
                result = solve_current(request, engine_choice)
        except Exception as exc:
            # Audit (P1.8): a solver crash still leaves telemetry. Re-raise
            # after recording — the caller's error handling is unchanged.
            _record_solve_run(version, department, request,
                              {"assignments": [], "conflicts": []},
                              round((time.perf_counter() - started) * 1000),
                              status="error", error=exc, engine=engine_choice)
            raise
        if full_solve:
            store_assignments(version, result["assignments"], expected_updated_at=expected_revision)
        else:
            target_ids = {s["id"] for s in request["sessions"]}
            with locked_assignment_versions([version.pk], version._state.db or "default") as locked:
                if locked[0].updated_at.isoformat() != expected_revision:
                    raise SnapshotVersionConflict("draft changed while solving; reload before publishing")
                Assignment.objects.filter(version=version, session_id__in=target_ids).delete()
                Assignment.objects.bulk_create(
                    Assignment(
                        version=version,
                        session_id=row["session_id"],
                        day=row["day"],
                        start=row["start"],
                        end=row["end"],
                        room_id=row["room_id"],
                        part_index=row.get("part_index"),
                        substitute_teacher=row.get("substitute_teacher"),
                    )
                    for row in result["assignments"]
                )
                version.refresh_from_db(fields=["updated_at"])
    finally:
        set_weights(previous)
    runtime_ms = round((time.perf_counter() - started) * 1000)
    _record_solve_run(version, department, request, result, runtime_ms, engine=engine_choice)
    return len(result["assignments"]), len(result["conflicts"])
