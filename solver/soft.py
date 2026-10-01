"""A2 S5 — soft preferences: home-department seat preference and gap minimisation.

Soft means never blocking: a placement that violates these is still legal, it
just costs more. Weights are declared once here so S9 scoring and the explain
output use the same numbers (one source of truth, no drift).

P25 sharing knob: `home_weight()` / `set_home_strength(x)` scale ONLY the
home-mismatch term in `home_cost` — the single application point both engines
rank through (heuristic `placement_cost`, CP-SAT mirrored penalty), so they
stay comparable. 0.0 = fully shared rooms (cross-faculty pooling), 1.0 =
historical default (goldens byte-identical), 4.0 = strong home bias, never a
hard block. P26 seam: this module-global default is what runtime weights override.
"""

from __future__ import annotations

from solver.grid import idle_slots
from solver.types import ContractError

HOME_MISMATCH = 5   # per session seated outside its own department
GAP_SLOT = 2        # per 30-minute idle slot for one section/teacher on one day
SCORE_WEIGHTS = {"home_mismatch": HOME_MISMATCH, "gap_slot": GAP_SLOT}

_HOME_STRENGTH = 1.0  # P25 knob default: historical behaviour, goldens untouched


def home_weight() -> float:
    """Current home-preference strength (default 1.0)."""
    return _HOME_STRENGTH


def set_home_strength(value: float) -> None:
    """Set the home-preference strength in [0.0, 4.0]; anything else raises loudly."""
    global _HOME_STRENGTH
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and 0.0 <= value <= 4.0
    if not ok:
        raise ContractError("home_strength", [f"strength {value!r} must be a number in 0.0-4.0"])
    _HOME_STRENGTH = float(value)


def home_cost(session: dict, room: dict) -> float:
    """Rooms are shared cross-faculty; home department is a weight, not a block."""
    dept = session.get("dept")
    if not dept or room.get("home_dept") is None:
        return 0
    if room["home_dept"] == dept:
        return 0
    return HOME_MISMATCH * _HOME_STRENGTH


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
