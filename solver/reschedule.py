"""A2 S11-R2 — minimal-change disruption repair (pure dicts, no Django).

`plan_reschedule(request, placements, events)` repairs an existing placement list under
disruption events, changing only what the event forces (spec §2.2 coverage):
`room_unavailable` / `equipment_failure` move blocks same-day; `instructor_absent`
day-moves them when `allow_day_move` is set; P3 (3.2) lifts the old D1 "no
substitutes" restriction additively — an `instructor_absent` event may carry
`substitutes: {session_id: teacher}` and those blocks are covered IN PLACE
(no move; `substitute_teacher` set on the row, change action `substituted`).
Qualification is the caller's gate (TeacherSkill lives above the solver); without
a substitute or a day move the block reports `disruption_unrepairable` with admin
guidance. `extra_class` places only the new session and never moves existing
blocks for it.

The frozen `solve()` is untouched — this is the additive solver surface A0-stamped in
spec §2.1. Deterministic by construction: no randomness, stable sorts only, events
processed in the order received. Reuses `solver.solver._State` (same lane) so placement
legality can never drift from the engine that produced the placements.

`changes[]` has one entry per touched block: `"moved"` (now somewhere new — a placed
extra class reports `from: null`) or `"unplaced"` (dropped, `to: null`).
"""

from __future__ import annotations

from solver import soft
from solver.grid import (
    DAY_END_MIN,
    DAY_NAMES,
    DAY_START_MIN,
    SLOT_MIN,
    _schedulable_days,
    start_times,
    to_hhmm,
    to_minutes,
)
from solver.solver import _State
from solver.types import ContractError, normalize_request, normalize_session

EVENT_KINDS = ("instructor_absent", "room_unavailable", "equipment_failure", "extra_class")
ROOM_EVENT_KINDS = ("room_unavailable", "equipment_failure")
RESCHEDULE_CODES = (
    "disruption_unrepairable",  # no feasible minimal fix under the event's policy
    "no_alternative_room",      # room-based event: no alternative slot/room same-day
    "unplaced_session",         # a block (or a requested extra class) could not be placed
)


def _grid_problem(row: dict) -> str | None:
    """A placement row must sit on the 08:00-18:00, 30-minute grid, Mon-Sun."""
    day = row["day"]
    if isinstance(day, bool) or not isinstance(day, int) or not 0 <= day <= 6:
        return f"day {day!r} is not 0-6"
    start, end = row["start"], row["end"]
    if not isinstance(start, str) or not isinstance(end, str):
        return "start/end must be HH:MM strings"
    try:
        start_min, end_min = to_minutes(start), to_minutes(end)
    except ValueError:
        return f"times {start!r}-{end!r} are not HH:MM"
    if not DAY_START_MIN <= start_min < end_min <= DAY_END_MIN:
        return f"{start}-{end} is outside the 08:00-18:00 grid"
    if start_min % SLOT_MIN:
        return f"start {start} is off the 30-minute grid"
    return None


def _validate(request: dict, placements, events) -> dict:
    """Shape gate first — drift stops the line before any repair work (spec §2.1)."""
    if not isinstance(placements, (list, tuple)):
        raise ContractError("RescheduleInput", ["placements must be a list"])
    if not isinstance(events, (list, tuple)):
        raise ContractError("RescheduleInput", ["events must be a list"])
    payload = normalize_request(request)  # frozen solver shapes; raises on drift
    index = {s["id"]: s for s in payload["sessions"]}
    rooms = {r["id"]: r for r in payload["rooms"]}
    teacher_ids = ({s.get("teacher_id") for s in payload["sessions"]}
                   | {row.get("substitute_teacher") for row in placements if isinstance(row, dict)}) - {None}
    problems: list = []
    for row in placements:
        if not isinstance(row, dict):
            problems.append("each placement must be a dict")
            continue
        missing = [key for key in ("session_id", "room_id", "day", "start", "end") if key not in row]
        if missing:
            problems.append(f"placement missing {missing}")
            continue
        if row["session_id"] not in index:
            problems.append(f"placement references unknown session {row['session_id']!r}")
        if row["room_id"] not in rooms:
            problems.append(f"placement references unknown room {row['room_id']!r}")
        grid_problem = _grid_problem(row)
        if grid_problem:
            problems.append(grid_problem)
    for event in events:
        if not isinstance(event, dict) or event.get("kind") not in EVENT_KINDS:
            problems.append(f"event {event!r} must be a dict with kind in {EVENT_KINDS}")
            continue
        kind = event["kind"]
        if kind in ROOM_EVENT_KINDS:
            days = _room_days(event)
            if not (
                isinstance(event.get("room"), str)
                and isinstance(days, list)
                and days
                and all(isinstance(d, int) and not isinstance(d, bool) and 0 <= d <= 6 for d in days)
            ):
                problems.append(f"room event needs room:str and day:0-6 or days:[0-6], got {event!r}")
            elif event["room"] not in rooms:
                problems.append(f"room event targets unknown room {event['room']!r}")
        elif kind == "instructor_absent":
            if not (
                isinstance(event.get("teacher"), str)
                and event["teacher"]
                and isinstance(event.get("day"), int)
                and not isinstance(event.get("day"), bool)
                and 0 <= event["day"] <= 6
                and isinstance(event.get("allow_day_move"), bool)
            ):
                problems.append(f"instructor_absent needs teacher:str, day:0-6, allow_day_move:bool, got {event!r}")
            elif event["teacher"] not in teacher_ids:
                problems.append(f"instructor_absent targets unknown teacher {event['teacher']!r}")
            substitutes = event.get("substitutes")
            if substitutes is not None:
                if not isinstance(substitutes, dict) or not all(
                    isinstance(sid, str) and sid and isinstance(name, str) and name.strip()
                    for sid, name in substitutes.items()
                ):
                    problems.append(
                        f"instructor_absent substitutes must map session ids to non-empty names, got {substitutes!r}")
                else:
                    known = {row["session_id"] for row in placements
                             if row.get("day") == event["day"]
                             and (row.get("substitute_teacher")
                                  or index.get(row["session_id"], {}).get("teacher_id")) == event["teacher"]}
                    unknown = [sid for sid in substitutes if sid not in known]
                    if unknown:
                        problems.append(
                            f"instructor_absent substitutes name sessions the absent teacher does not teach that day: {unknown}")
                    unavailable = {item.get("teacher") for item in events
                                   if isinstance(item, dict) and item.get("kind") == "instructor_absent"
                                   and item.get("day") == event.get("day")}
                    if unavailable.intersection(substitutes.values()):
                        problems.append("a substitute cannot be an absent teacher on that day")
        else:  # extra_class
            session = event.get("session")
            if not isinstance(session, dict):
                problems.append(f"extra_class needs a session dict, got {event!r}")
            elif session.get("id") in index:
                problems.append(f"extra_class id {session.get('id')!r} already exists in the request")
            else:
                try:
                    normalize_session(session)
                except ContractError as exc:
                    problems.append(f"extra_class session invalid: {exc}")
                if session.get("parts"):
                    problems.append("extra_class with `parts` (split) is out of scope in v1")
    if problems:
        raise ContractError("RescheduleInput", problems)
    return payload


def _slot(row: dict) -> dict:
    return {"day": row["day"], "start": row["start"], "end": row["end"], "room_id": row["room_id"]}


def _part(row: dict):
    value = row.get("part_index")
    return -1 if value is None else value


def _room_days(event) -> list:
    # Choice: one room event carries a `days` array (smaller diff than N per-day events).
    days = event.get("days", event.get("day"))
    if isinstance(days, bool):
        return []
    if isinstance(days, int):
        return [days]
    if isinstance(days, list):
        return list(days)
    return []


def _best(state: _State, session: dict, days, duration: int, blocked: set):
    """Cheapest legal slot over `days`, outside every `(room, day)` closed by the events."""
    best = None
    for day in days:
        for start in start_times(duration):
            end = start + duration
            for room_index, room_id in enumerate(state.room_order):
                if (room_id, day) in blocked:
                    continue
                if state.can_place(session, day, start, end, room_id) is not None:
                    continue
                rank = (soft.placement_cost(state, session, day, start, end, room_id), day, start, room_index)
                if best is None or rank < best[0]:
                    best = (rank, day, start, end, room_id)
    if best is None:
        return None
    return {"day": best[1], "start": to_hhmm(best[2]), "end": to_hhmm(best[3]), "room_id": best[4]}


def _record(changes: dict, row: dict, action: str, origin: dict, target, reason: str, escalated: bool = False) -> None:
    """One entry per touched block; a second touch updates it (never duplicates)."""
    key = (row["session_id"], row.get("part_index"))
    entry = changes.get(key)
    if entry is None:
        entry = {"session_id": key[0], "action": action, "from": origin, "to": target, "reason": reason}
        if key[1] is not None:
            entry["part_index"] = key[1]
        if escalated:
            entry["escalated"] = True
        changes[key] = entry
        return
    entry["action"] = action
    entry["to"] = target
    entry["reason"] = reason
    if escalated:
        entry["escalated"] = True
    elif "escalated" in entry:
        del entry["escalated"]


def _effective_session(row, sessions):
    session = sessions[row["session_id"]]
    return {**session, "teacher_id": row["substitute_teacher"]} if row.get("substitute_teacher") else session


def _apply_room_event(event, state, sessions, rows, changes, conflicts, blocked) -> None:
    kind = event["kind"]
    days = _room_days(event)
    span = ", ".join(DAY_NAMES[d] for d in sorted(days))
    label = (
        f"room {event['room']} unavailable on {span}"
        if kind == "room_unavailable"
        else f"equipment failure in {event['room']} on {span}"
    )
    affected = sorted(
        (row for row in rows if row["room_id"] == event["room"] and row["day"] in days),
        key=lambda row: (row["session_id"], _part(row), row["start"]),
    )
    for row in affected:
        session = _effective_session(row, sessions)
        origin = _slot(row)
        duration = to_minutes(row["end"]) - to_minutes(row["start"])
        state.remove(session, row["day"], to_minutes(row["start"]), to_minutes(row["end"]), row["room_id"])
        target = _best(state, session, [row["day"]], duration, blocked)
        if target is None:
            rows.remove(row)
            conflicts.append({
                "code": "no_alternative_room",
                "session_id": row["session_id"],
                "detail": f"{label}; no same-day alternative",
            })
            _record(changes, row, "unplaced", origin, None,
                    f"{label}; no same-week slot — escalate: cancel or allow day move", escalated=True)
            continue
        row.update({"start": target["start"], "end": target["end"], "room_id": target["room_id"]})
        state.add(session, row["day"], to_minutes(row["start"]), to_minutes(row["end"]), row["room_id"])
        _record(
            changes, row, "moved", origin, target,
            f"{label}; moved to {target['room_id']} {target['start']}-{target['end']}",
        )


def _apply_instructor_absent(event, state, sessions, rows, changes, conflicts, blocked) -> None:
    teacher, day = event["teacher"], event["day"]
    label = f"teacher {teacher} absent on {DAY_NAMES[day]}"
    # P3 (3.2): an explicitly chosen substitute covers the block IN PLACE — no
    # move at all, the class keeps its slot and the row records who stood in.
    # Qualification is the caller's gate (TeacherSkill lives above the solver);
    # the solver only records what it was told, exactly like `parts`.
    substitutes = event.get("substitutes") or {}
    other_days = [d for d in _schedulable_days(state.rooms) if d != day] if event["allow_day_move"] else []
    affected = sorted(
        (row for row in rows if _effective_session(row, sessions).get("teacher_id") == teacher and row["day"] == day),
        key=lambda row: (row["session_id"], _part(row), row["start"]),
    )
    for row in affected:
        session = _effective_session(row, sessions)
        origin = _slot(row)
        substitute = substitutes.get(row["session_id"])
        if substitute:
            start, end = to_minutes(row["start"]), to_minutes(row["end"])
            state.remove(session, row["day"], start, end, row["room_id"])
            covered = {**session, "teacher_id": substitute}
            reason = state.can_place(covered, row["day"], start, end, row["room_id"])
            if reason is not None:
                raise ContractError("Substitute", [f"{substitute} cannot cover {row['session_id']}: {reason}"])
            state.add(covered, row["day"], start, end, row["room_id"])
            row["substitute_teacher"] = substitute
            _record(
                changes, row, "substituted", origin, origin,
                f"{label}; covered in place by substitute {substitute}",
            )
            continue
        duration = to_minutes(row["end"]) - to_minutes(row["start"])
        state.remove(session, row["day"], to_minutes(row["start"]), to_minutes(row["end"]), row["room_id"])
        target = _best(state, session, other_days, duration, blocked)
        if target is None:
            rows.remove(row)
            guidance = (
                "no other day fits - cancel with note"
                if event["allow_day_move"]
                else "no day move allowed; pick a substitute or escalate with allow_day_move or cancel with note"
            )
            conflicts.append({
                "code": "disruption_unrepairable",
                "session_id": row["session_id"],
                "detail": f"{label}; {guidance}",
            })
            _record(changes, row, "unplaced", origin, None, f"{label}; {guidance}")
            continue
        row.update({"day": target["day"], "start": target["start"], "end": target["end"], "room_id": target["room_id"]})
        state.add(session, row["day"], to_minutes(row["start"]), to_minutes(row["end"]), row["room_id"])
        _record(
            changes, row, "moved", origin, target,
            f"{label}; moved to {DAY_NAMES[target['day']]} {target['start']}-{target['end']} in {target['room_id']}",
        )


def _apply_extra_class(event, state, sessions, rows, changes, conflicts, blocked) -> None:
    """Place only the new session; existing blocks never move for an extra class (v1)."""
    session = normalize_session(event["session"])
    sessions[session["id"]] = session  # later events must be able to find the new block
    days = list(_schedulable_days(state.rooms))
    target = _best(state, session, days, session["duration_min"], blocked)
    if target is None:
        conflicts.append({
            "code": "unplaced_session",
            "session_id": session["id"],
            "detail": "extra class could not be placed anywhere this week",
        })
        _record(changes, {"session_id": session["id"]}, "unplaced", None, None, "extra class could not be placed")
        return
    row = {"session_id": session["id"], "day": target["day"], "start": target["start"],
           "end": target["end"], "room_id": target["room_id"]}
    rows.append(row)
    state.add(session, row["day"], to_minutes(row["start"]), to_minutes(row["end"]), row["room_id"])
    _record(
        changes, row, "moved", None, target,
        f"extra class placed on {DAY_NAMES[target['day']]} {target['start']}-{target['end']} in {target['room_id']}",
    )


def plan_reschedule(request: dict, placements: list, events: list) -> dict:
    """Minimal-change repair of `placements` under `events` (spec §2.1).

    Returns `{"assignments": [...], "changes": [...], "conflicts": [...],
    "stats": {"changed": int, "total": int}}`. Untouched blocks come back identical;
    unresolved blocks are dropped from `assignments` and reported in `changes`/`conflicts`.
    """
    payload = _validate(request, placements, events)
    sessions = {s["id"]: s for s in payload["sessions"]}
    state = _State(payload)
    rows = [dict(row) for row in placements]
    for row in rows:
        session = _effective_session(row, sessions)
        state.add(session, row["day"], to_minutes(row["start"]), to_minutes(row["end"]), row["room_id"])

    blocked = {(event["room"], day) for event in events if event["kind"] in ROOM_EVENT_KINDS for day in _room_days(event)}
    changes: dict = {}
    conflicts: list = []
    for event in events:
        if event["kind"] in ROOM_EVENT_KINDS:
            _apply_room_event(event, state, sessions, rows, changes, conflicts, blocked)
        elif event["kind"] == "instructor_absent":
            _apply_instructor_absent(event, state, sessions, rows, changes, conflicts, blocked)
        else:  # extra_class — the validation gate has proven the kind
            _apply_extra_class(event, state, sessions, rows, changes, conflicts, blocked)
    ordered = [changes[key] for key in sorted(changes, key=lambda key: (key[0], key[1] if key[1] is not None else -1))]
    for row in rows:
        row.setdefault("substitute_teacher", None)
    return {
        "assignments": rows,
        "changes": ordered,
        "conflicts": conflicts,
        "stats": {"changed": len(ordered), "total": len(placements)},
    }
