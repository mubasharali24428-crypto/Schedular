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

Phase 3 generalizes the seam into one runtime weight dict (`set_weights` /
`runtime_weights`): every term below composes in `placement_cost`, and every
new strength defaults to a value that reproduces historical behavior exactly
(new terms default to 0.0 — off — so S10 goldens cannot move until an admin
turns them up). CP-SAT still mirrors `home_cost` only (documented omission);
the heuristic ranking is where the phase-3 terms apply.
"""

from __future__ import annotations

from contextvars import ContextVar

from solver.grid import idle_slots
from solver.types import CAPACITY_BUFFER_PERCENT, ContractError

HOME_MISMATCH = 5   # per session seated outside its own department
GAP_SLOT = 2        # per 30-minute idle slot for one section/teacher on one day
ROOM_CHANGE = 5     # per same-day adjacency where a teacher switches rooms
BUFFER_PENALTY = 8  # per adjacency where the gap before the next block is under the buffer
AVOID_SLOT = 4      # per 30-minute slot of a block overlapping an avoided window
PREFER_BONUS = 3    # per 30-minute slot of a block inside a preferred window
WASTE_STEP = 10     # one penalty unit per this many empty seats in the room

# P3: the tunable weight surface (3.4 editor / 3.5 profiles). Strengths are
# 0.0-4.0 floats; the buffer is whole minutes. Defaults = historical behavior:
# home 1.0 + gap 1.0 were always on, everything else was never scored.
WEIGHT_DEFAULTS = {
    "home_strength": 1.0,
    "gap_strength": 1.0,
    "waste_strength": 0.0,
    "room_moves_strength": 0.0,
}
WEIGHT_KEYS = tuple(WEIGHT_DEFAULTS)
BUFFER_KEY = "teacher_buffer_min"
BUFFER_DEFAULT = 0
WEIGHT_MIN, WEIGHT_MAX = 0.0, 4.0
BUFFER_MAX = 120
# Council F10 (rule-builder v1): the first built rule beyond the buffer — a
# teacher's total teaching minutes per day, capped. 0 = off (historical).
DAILY_CAP_KEY = "teacher_daily_cap_min"
DAILY_CAP_DEFAULT = 0
DAILY_CAP_MAX = 600
DAILY_CAP_PENALTY = 8  # per full 30-minute slot the day runs over the cap

_RUNTIME: ContextVar[dict | None] = ContextVar("solver_weights", default=None)


def validate_weights(raw) -> dict:
    """Validate a weights dict; returns the cleaned copy or raises ContractError.

    Fail-loud on purpose: a typo'd key or out-of-range strength reaching the
    solver silently would make solves unexplainable. The persisted profile is
    only ever written through here.
    """
    if not isinstance(raw, dict):
        raise ContractError("Weights", ["weights must be a dict"])
    problems: list[str] = []
    cleaned: dict = {}
    for key, value in raw.items():
        if key == BUFFER_KEY:
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= BUFFER_MAX:
                problems.append(f"{key} {value!r} must be an int 0-{BUFFER_MAX}")
            else:
                cleaned[key] = value
            continue
        if key == DAILY_CAP_KEY:
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= DAILY_CAP_MAX:
                problems.append(f"{key} {value!r} must be an int 0-{DAILY_CAP_MAX}")
            else:
                cleaned[key] = value
            continue
        if key not in WEIGHT_DEFAULTS:
            problems.append(f"unknown weight {key!r}")
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            problems.append(f"{key} {value!r} must be a number {WEIGHT_MIN}-{WEIGHT_MAX}")
        elif not WEIGHT_MIN <= value <= WEIGHT_MAX:
            problems.append(f"{key} {value!r} must be a number {WEIGHT_MIN}-{WEIGHT_MAX}")
        else:
            cleaned[key] = float(value)
    if problems:
        raise ContractError("Weights", problems)
    return cleaned


def runtime_weights() -> dict:
    """The live weight dict: defaults overridden by whatever runtime set."""
    weights = dict(WEIGHT_DEFAULTS)
    weights[BUFFER_KEY] = BUFFER_DEFAULT
    weights[DAILY_CAP_KEY] = DAILY_CAP_DEFAULT
    weights.update(_RUNTIME.get() or {})
    return weights


def set_weights(partial: dict) -> None:
    """Override a subset of weights (validated); unknown keys raise loudly."""
    _RUNTIME.set({**(_RUNTIME.get() or {}), **validate_weights(partial)})


def reset_weights() -> None:
    """Drop every runtime override — back to the pinned defaults."""
    _RUNTIME.set(None)


def weight(key: str) -> float:
    return runtime_weights()[key]


def home_weight() -> float:
    """Current home-preference strength (default 1.0)."""
    return weight("home_strength")


def set_home_strength(value: float) -> None:
    """Set the home-preference strength in [0.0, 4.0]; anything else raises loudly.

    Kept as the P25 seam: set_weights({"home_strength": value}) with the same
    validation and the same failure.
    """
    set_weights({"home_strength": value})


def _needed_strength(session: dict) -> int:
    """Capacity the block needs (solver.capacity_needed twin; types import keeps
    this module free of the solver.py cycle)."""
    strength = session.get("combined_strength", 0)
    if session.get("is_merged"):
        return strength + -(-(strength * CAPACITY_BUFFER_PERCENT) // 100)
    return strength


def home_cost(session: dict, room: dict) -> float:
    """Rooms are shared cross-faculty; home department is a weight, not a block."""
    dept = session.get("dept")
    if not dept or room.get("home_dept") is None:
        return 0
    if room["home_dept"] == dept:
        return 0
    return HOME_MISMATCH * home_weight()


def waste_cost(session: dict, room: dict) -> int:
    """Empty seats in 10-seat steps (3.8): a 20-student session in a 100-seat
    hall wastes 80 seats = 8 units * waste_strength. 0 when the room fits."""
    slack = room.get("capacity", 0) - _needed_strength(session)
    return max(0, slack) // WASTE_STEP


def _teacher_blocks(state, session: dict, day: int) -> list:
    teacher = session.get("teacher_id")
    if not teacher:
        return []
    return list(state.busy["teacher"].get((teacher, day), ()))


def room_change_cost(state, session: dict, day: int, start: int, end: int, room_id: str) -> int:
    """Room moves (3.5 'minimize room moves'): each same-day ADJACENT block of
    the same teacher held in a different room costs ROOM_CHANGE. The candidate
    block is never in the maps yet — callers rank before adding."""
    if not weight("room_moves_strength"):
        return 0
    teacher = session.get("teacher_id")
    if not teacher:
        return 0
    touches = 0
    for other_start, other_end, other_room in state.block_room.get(("teacher", teacher, day), ()):
        adjacent = end == other_start or start == other_end
        if adjacent and other_room != room_id:
            touches += 1
    return touches * ROOM_CHANGE


def buffer_cost(state, session: dict, day: int, start: int, end: int) -> int:
    """Buffer-time rule (3.11): a gap between this block and the teacher's
    neighbouring block that is under `teacher_buffer_min` costs BUFFER_PENALTY
    per affected neighbour. 0 minutes of buffer = historical behavior."""
    buffer_min = weight(BUFFER_KEY)
    if not buffer_min or not isinstance(buffer_min, int):
        return 0
    breaches = 0
    for other_start, other_end in _teacher_blocks(state, session, day):
        if end <= other_start:
            gap = other_start - end
        elif other_end <= start:
            gap = start - other_end
        else:
            gap = 0  # overlapping busy maps cannot happen post can_place; treat as breach
        if gap < buffer_min:
            breaches += 1
    return breaches * BUFFER_PENALTY


def _slot_cost(session: dict, day: int, start: int, end: int, key: str) -> int:
    """30-minute slots of the block inside the teacher's `prefer`/`avoid` windows."""
    total = 0
    for window in session.get(key) or ():
        if window["day"] != day:
            continue
        w_start, w_end = window["start"], window["end"]
        overlap = min(end, w_end) - max(start, w_start)
        if overlap > 0:
            total += -(-overlap // 30)
    return total


def availability_cost(session: dict, day: int, start: int, end: int) -> int:
    """Teacher availability preferences (3.9): avoided windows cost, preferred
    windows reward (negative). Absent lists cost nothing."""
    avoid = _slot_cost(session, day, start, end, "avoid") * AVOID_SLOT
    prefer = _slot_cost(session, day, start, end, "prefer") * PREFER_BONUS
    return avoid - prefer


def gap_delta(busy: dict, resources: list, day: int, start: int, end: int) -> int:
    """Extra idle slots this block creates for each of its sections/teacher that day."""
    delta = 0
    for kind, key in resources:
        blocks = list(busy[kind].get((key, day), ()))
        delta += idle_slots(blocks + [(start, end)]) - idle_slots(blocks)
    return delta * GAP_SLOT


def daily_cap_cost(state, session: dict, day: int, start: int, end: int) -> int:
    """Daily-hours rule (council F10): the teacher's total teaching minutes
    that day, including this block, running over `teacher_daily_cap_min` cost
    DAILY_CAP_PENALTY per full 30-minute slot of overrun. 0 = off (historical
    behavior — the default, so goldens stay byte-identical)."""
    cap = weight(DAILY_CAP_KEY)
    if not cap or not isinstance(cap, int):
        return 0
    total = end - start + sum(o_end - o_start
                              for o_start, o_end in _teacher_blocks(state, session, day))
    overrun = total - cap
    if overrun <= 0:
        return 0
    return -(-overrun // 30) * DAILY_CAP_PENALTY


def placement_cost(state, session: dict, day: int, start: int, end: int, room_id: str) -> int:
    """The one soft ranking both engines read. Every term scales through
    `weight()`, so the 3.4 weight editor drives the whole surface from here."""
    weights = runtime_weights()
    cost = home_cost(session, state.rooms[room_id])
    cost += gap_delta(state.busy, state.resources(session, room_id), day, start, end) * weights["gap_strength"]
    cost += waste_cost(session, state.rooms[room_id]) * weights["waste_strength"]
    cost += room_change_cost(state, session, day, start, end, room_id) * weights["room_moves_strength"]
    cost += buffer_cost(state, session, day, start, end)
    cost += daily_cap_cost(state, session, day, start, end)
    cost += availability_cost(session, day, start, end)
    return cost
