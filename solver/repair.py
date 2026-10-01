"""A2 S8 — teacher change requests.

Domain rule (AGENTS.md): a request is a same-day room swap only; a day move
happens only when the request explicitly asks for it (`allow_day_move`). The
solver answers a request — accepted requests show up as changed assignments,
every rejection appears in `conflicts` with its `request_id` so A3/A4 can show
the teacher why. Accepting or rejecting a request in the database is A1's call.
"""

from __future__ import annotations

from solver.grid import start_times, to_minutes

DAY_MOVE_CODE = "day_move_not_allowed"
NO_TARGET_CODE = "change_request_no_target"
OFF_GRID_CODE = "slot_not_on_grid"


def _target(placements: list, index: dict, request: dict):
    """The teacher's placed block this request talks about, or (None, reason).

    Single-block only, and never a silent pick: when several of the teacher's
    blocks qualify and the request does not disambiguate, there is no target —
    acting on the first match would move a class the teacher did not mean.
    """
    candidates = [
        placement
        for placement in placements
        if index[placement["session_id"]].get("teacher_id") == request["teacher"] and "part_index" not in placement
    ]
    if not candidates:
        return None, "no placed session for this teacher"
    proposed_duration = request.get("proposed_duration")
    if proposed_duration is not None:
        matched = [p for p in candidates if index[p["session_id"]]["duration_min"] == proposed_duration]
        if len(matched) == 1:
            return matched[0], None
        return None, "proposed_duration does not single out one of this teacher's classes"
    if len(candidates) > 1:
        return None, "several of this teacher's classes qualify; specify proposed_duration"
    return candidates[0], None


def _reject(code: str, session_id, request: dict, detail: str) -> dict:
    """`session_id` is None when the request could not even be attached to a session."""
    return {"code": code, "session_id": session_id, "request_id": request["id"], "detail": detail}


def apply_requests(state, index: dict, placements: list, requests: list) -> list:
    """Mutate `placements` in place for accepted requests; return rejection conflicts."""
    conflicts: list = []
    pending = sorted((r for r in requests if r["status"] == "pending"), key=lambda r: r["id"])
    for request in pending:
        placement, no_target_reason = _target(placements, index, request)
        if placement is None:
            conflicts.append(_reject(NO_TARGET_CODE, None, request, no_target_reason))
            continue
        session = index[placement["session_id"]]
        day = placement["day"] if request["proposed_day"] is None else request["proposed_day"]
        if day != placement["day"] and not request.get("allow_day_move"):
            conflicts.append(
                _reject(DAY_MOVE_CODE, session["id"], request, "same-day room swap only; set allow_day_move to move days")
            )
            continue
        start = placement["start"] if request["proposed_start"] is None else to_minutes(request["proposed_start"])
        duration = session["duration_min"] if request["proposed_duration"] is None else request["proposed_duration"]
        room_id = placement["room_id"] if request["proposed_room"] is None else request["proposed_room"]
        end = start + duration
        if start not in start_times(duration):
            conflicts.append(
                _reject(OFF_GRID_CODE, session["id"], request, "proposed start is off the 08:00-18:00 half-hour grid")
            )
            continue
        state.remove(session, placement["day"], placement["start"], placement["end"], placement["room_id"])
        reason = state.can_place(session, day, start, end, room_id)
        if reason is not None:
            state.add(session, placement["day"], placement["start"], placement["end"], placement["room_id"])
            conflicts.append(_reject(reason, session["id"], request, f"proposed slot rejected: {reason}"))
            continue
        placement.update({"day": day, "start": start, "end": end, "room_id": room_id})
        state.add(session, day, start, end, room_id)
    return conflicts
