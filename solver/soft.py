"""A2 S5 — soft preferences: home-department seat preference and gap minimisation.

Soft means never blocking: a placement that violates these is still legal, it
just costs more. Weights are declared once here so S9 scoring and the explain
output use the same numbers (one source of truth, no drift).
"""

from __future__ import annotations

from solver.grid import idle_slots

HOME_MISMATCH = 5   # per session seated outside its own department
GAP_SLOT = 2        # per 30-minute idle slot for one section/teacher on one day
SCORE_WEIGHTS = {"home_mismatch": HOME_MISMATCH, "gap_slot": GAP_SLOT}


def home_cost(session: dict, room: dict) -> int:
    """Rooms are shared cross-faculty; home department is a weight, not a block."""
    dept = session.get("dept")
    if not dept or room.get("home_dept") is None:
        return 0
    return 0 if room["home_dept"] == dept else HOME_MISMATCH


def gap_delta(busy: dict, resources: list, day: int, start: int, end: int) -> int:
    """Extra idle slots this block creates for each of its sections/teacher that day."""
    delta = 0
    for kind, key in resources:
        blocks = list(busy[kind].get((key, day), ()))
        delta += idle_slots(blocks + [(start, end)]) - idle_slots(blocks)
    return delta * GAP_SLOT


def placement_cost(state, session: dict, day: int, start: int, end: int, room_id: str) -> int:
    return home_cost(session, state.rooms[room_id]) + gap_delta(
        state.busy, state.resources(session, room_id), day, start, end
    )
