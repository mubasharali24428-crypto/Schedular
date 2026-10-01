"""A2 S11-R1 — minimal-change disruption repair (pure dicts, no Django).

`plan_reschedule(request, placements, events)` repairs an existing placement list under
disruption events, changing only what the event forces. R1 scope (spec §2.3): the
validation gate + the same-day room-move repair for `room_unavailable` /
`equipment_failure`. `instructor_absent` and `extra_class` land in R2, and the frozen
`solve()` is untouched — this is the additive solver surface A0-stamped in spec §2.1.

Deterministic by construction: no randomness, stable sorts only, events processed in
the order received. Reuses `solver.solver._State` (same lane) so placement legality can
never drift from the engine that produced the placements.
"""

from __future__ import annotations

from solver import soft
from solver.grid import DAY_END_MIN, DAY_NAMES, DAY_START_MIN, SLOT_MIN, start_times, to_hhmm, to_minutes
from solver.solver import _State
from solver.types import ContractError, normalize_request

EVENT_KINDS = ("instructor_absent", "room_unavailable", "equipment_failure", "extra_class")
R1_IMPLEMENTED = ("room_unavailable", "equipment_failure")
RESCHEDULE_CODES = (
    "disruption_unrepairable",  # no feasible minimal fix under the event's policy (R2: instructor_absent)
    "no_alternative_room",      # room-based event: no alternative slot/room same-day
    "unplaced_session",         # reused verbatim: a block could not be placed (R2: extra_class)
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
        if event["kind"] in R1_IMPLEMENTED and not (
            isinstance(event.get("room"), str)
            and isinstance(event.get("day"), int)
            and not isinstance(event.get("day"), bool)
            and 0 <= event["day"] <= 6
        ):
            problems.append(f"room event needs room:str and day:0-6, got {event!r}")
    if problems:
        raise ContractError("RescheduleInput", problems)
    return payload


def _slot(row: dict) -> dict:
    return {"day": row["day"], "start": row["start"], "end": row["end"], "room_id": row["room_id"]}


def _part(row: dict):
    value = row.get("part_index")
    return -1 if value is None else value


def _best_same_day(state: _State, session: dict, day: int, duration: int, blocked: set):
    """Cheapest legal same-day slot outside every `(room, day)` closed by the events."""
    best = None
    for start in start_times(duration):
        end = start + duration
        for room_index, room_id in enumerate(state.room_order):
            if (room_id, day) in blocked:
                continue
            if state.can_place(session, day, start, end, room_id) is not None:
                continue
            rank = (soft.placement_cost(state, session, day, start, end, room_id), start, room_index)
            if best is None or rank < best[0]:
                best = (rank, start, end, room_id)
    if best is None:
        return None
    return {"day": day, "start": to_hhmm(best[1]), "end": to_hhmm(best[2]), "room_id": best[3]}


def _record(changes: dict, row: dict, action: str, origin: dict, target, reason: str) -> None:
    """One entry per touched block; a second touch updates it (never duplicates)."""
    key = (row["session_id"], row.get("part_index"))
    entry = changes.get(key)
    if entry is None:
        entry = {"session_id": key[0], "action": action, "from": origin, "to": target, "reason": reason}
        if key[1] is not None:
            entry["part_index"] = key[1]
        changes[key] = entry
        return
    entry["action"] = action
    entry["to"] = target
    entry["reason"] = reason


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
        session = sessions[row["session_id"]]
        state.add(session, row["day"], to_minutes(row["start"]), to_minutes(row["end"]), row["room_id"])

    blocked = {(event["room"], event["day"]) for event in events if event["kind"] in R1_IMPLEMENTED}
    changes: dict = {}
    conflicts: list = []
    for event in events:
        kind = event["kind"]
        if kind not in R1_IMPLEMENTED:
            raise ValueError(f"{kind!r} is not implemented in R1 (spec §2.3 R2 owns it)")
        label = (
            f"room {event['room']} unavailable on {DAY_NAMES[event['day']]}"
            if kind == "room_unavailable"
            else f"equipment failure in {event['room']} on {DAY_NAMES[event['day']]}"
        )
        affected = sorted(
            (row for row in rows if (row["room_id"], row["day"]) == (event["room"], event["day"])),
            key=lambda row: (row["session_id"], _part(row), row["start"]),
        )
        for row in affected:
            session = sessions[row["session_id"]]
            origin = _slot(row)
            duration = to_minutes(row["end"]) - to_minutes(row["start"])
            state.remove(session, row["day"], to_minutes(row["start"]), to_minutes(row["end"]), row["room_id"])
            target = _best_same_day(state, session, row["day"], duration, blocked)
            if target is None:
                rows.remove(row)
                conflicts.append({
                    "code": "no_alternative_room",
                    "session_id": row["session_id"],
                    "detail": f"{label}; no same-day alternative",
                })
                _record(changes, row, "unplaced", origin, None, f"{label}; no same-day alternative")
                continue
            row.update({"start": target["start"], "end": target["end"], "room_id": target["room_id"]})
            state.add(session, row["day"], to_minutes(row["start"]), to_minutes(row["end"]), row["room_id"])
            _record(
                changes, row, "moved", origin, target,
                f"{label}; moved to {target['room_id']} {target['start']}-{target['end']}",
            )
    ordered = [changes[key] for key in sorted(changes, key=lambda key: (key[0], key[1] if key[1] is not None else -1))]
    return {
        "assignments": rows,
        "changes": ordered,
        "conflicts": conflicts,
        "stats": {"changed": len(ordered), "total": len(placements)},
    }
