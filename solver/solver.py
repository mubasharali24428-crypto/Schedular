"""A2 solver entry point — deterministic constructive placement.

Frozen contract (AGENTS.md): `solve(request: dict) -> {assignments[], conflicts[], score}`.

Session map: S2 hard overlap (this file) · S3 capacity/room type · S4 lab windows ·
S5 soft home-pref/gaps · S6 splits · S7 merges · S8 same-day repair · S9 scoring.

Engine note (A0-visible): OR-Tools is the locked stack but A1's scaffold and
`requirements.txt` do not exist yet, so a dependency wait would violate
zero-blocking. S2-S9 run a deterministic constructive engine behind the frozen
signature; swapping in CP-SAT later is drop-in.
"""

from __future__ import annotations

from contextvars import ContextVar

from solver import repair, score, soft
from solver.grid import SCHEDULABLE_DAYS, _schedulable_days, overlaps, start_times, to_hhmm
from solver.types import CAPACITY_BUFFER_PERCENT, normalize_request, resources
from solver.windows import allows as windows_allow
from solver.windows import any_slot_open, has_mock

# Engine logic last changed in S9; S10 froze the samples and changed no placement rule.
SOLVED_SESSION = "A2 S10"
CONTRACT_VERSION = "s10"
MOCK_NOTE = " (MOCK-labelled windows — not official timings)"

# Phase 8.5 seam: an alternate ordering for restart variants, set only by
# solver/restarts.py. None (the default) means every loop below consumes the
# frozen hardest-first order exactly as before — the goldens cannot move.
_ORDER_HOOK: ContextVar = ContextVar("solver_order_hook", default=None)

# Reason codes A2 emits; A3/A5 match on these. S8 adds the change-request reasons.
CONFLICT_CODES = (
    "teacher_overlap",
    "section_overlap",
    "room_overlap",
    "capacity_exceeded",
    "room_type_mismatch",
    "window_violation",
    "unplaced_session",
    "day_move_not_allowed",
    "change_request_no_target",
    "slot_not_on_grid",
)

_ASSIGNMENT_KEYS = ("session_id", "day", "start", "end", "room_id")


class _State:
    """Weekly busy maps. Pure dicts, one instance per solve()."""

    def __init__(self, payload: dict) -> None:
        self.rooms = {room["id"]: room for room in payload["rooms"]}
        self.room_order = [room["id"] for room in payload["rooms"]]
        self.busy = {"room": {}, "teacher": {}, "section": {}}
        # P3 room-change term: busy maps carry (start, end) only; this parallel
        # map keeps the room so soft.room_change_cost can compare rooms. Only
        # the teacher kind is read today.
        self.block_room = {}
        for row in payload.get("fixed_assignments", []):
            self.add(row, row["day"], row["start"], row["end"], row["room_id"])

    def resources(self, session: dict, room_id: str):
        return resources(session, room_id)

    def room_fit(self, session: dict, room_id: str):
        """Structural fit: room type + capacity + required features. Soft fit (home dept) lives in soft.py."""
        room = self.rooms.get(room_id)
        if room is None:
            return "room_overlap"
        required = session.get("required_room_type")
        if required and room["type"] != required:
            return "room_type_mismatch"
        if room["capacity"] < capacity_needed(session):
            return "capacity_exceeded"
        needed = session.get("required_features") or []
        if needed and not set(needed) <= set(room.get("features") or []):
            return "feature_mismatch"
        return None

    def can_place(self, session: dict, day: int, start: int, end: int, room_id: str):
        """First failing reason code, or None when the placement is legal."""
        reason = self.room_fit(session, room_id)
        if reason is not None:
            return reason
        if not windows_allow(
            self.rooms[room_id]["windows"], day, start, end, session.get("windows_group")
        ):
            return "window_violation"
        for kind, key in self.resources(session, room_id):
            for other_start, other_end in self.busy[kind].get((key, day), ()):
                if overlaps(start, end, other_start, other_end):
                    return f"{kind}_overlap"
        return None

    def add(self, session: dict, day: int, start: int, end: int, room_id: str) -> None:
        for kind, key in self.resources(session, room_id):
            self.busy[kind].setdefault((key, day), []).append((start, end))
            if kind == "teacher":
                self.block_room.setdefault((kind, key, day), []).append((start, end, room_id))

    def remove(self, session: dict, day: int, start: int, end: int, room_id: str) -> None:
        for kind, key in self.resources(session, room_id):
            self.busy[kind].get((key, day), []).remove((start, end))
            if kind == "teacher":
                self.block_room.get((kind, key, day), []).remove((start, end, room_id))


def capacity_needed(session: dict) -> int:
    """Opt-in merges must fit combined_strength + 10% buffer; plain sessions exact.

    Integer arithmetic on purpose: `ceil(100 * 1.10) == 111` in floats.
    """
    strength = session["combined_strength"]
    if session.get("is_merged"):
        return strength + -(-(strength * CAPACITY_BUFFER_PERCENT) // 100)
    return strength


def _ordered(sessions: list) -> list:
    """Hardest first: merged groups, then big groups, long blocks, then id.

    Deterministic by construction — no tie can reorder goldens between runs.
    """
    return sorted(sessions, key=lambda s: (-int(s["is_merged"]), -s["combined_strength"], -s["duration_min"], s["id"]))


def _parts(session: dict) -> list:
    """Split blocks for one session; a session without `parts` is a single block."""
    parts = session.get("parts")
    if not parts:
        return [{"duration_min": session["duration_min"], "day": None}]
    return [dict(part) for part in parts]


def _candidates(state: _State, session: dict, day: int, duration: int | None = None) -> list:
    """Every legal slot on one day; S5 then picks the cheapest (was: first fit)."""
    duration = session["duration_min"] if duration is None else duration
    options = []
    for start in start_times(duration):
        end = start + duration
        for room_id in state.room_order:
            if state.can_place(session, day, start, end, room_id) is None:
                options.append(
                    {"session_id": session["id"], "day": day, "start": start, "end": end, "room_id": room_id}
                )
    return options


def _rank(state: _State, session: dict, placement: dict):
    """Soft cost first, then a stable tie-break so goldens never move on their own."""
    return (
        soft.placement_cost(state, session, placement["day"], placement["start"], placement["end"], placement["room_id"]),
        placement["day"],
        placement["start"],
        state.room_order.index(placement["room_id"]),
    )


def _find(state: _State, session: dict, duration: int | None = None, days=None):
    effective_days = days if days is not None else _schedulable_days(state.rooms)
    best = None
    for day in effective_days:
        for option in _candidates(state, session, day, duration):
            if best is None or _rank(state, session, option) < _rank(state, session, best):
                best = option
    return best


def _place_session(state: _State, session: dict):
    """Place every part of a session onto distinct days, or roll back cleanly.

    Returns (placements, None) on success or (None, reason) when nothing fitted —
    a half-placed split is never left in the week.
    """
    parts = _parts(session)
    split = len(parts) > 1
    used_days: list = []
    placements: list = []
    for index, part in enumerate(parts):
        fixed_day = part.get("day")
        if fixed_day is not None and fixed_day in used_days:
            _release(state, session, placements)
            return None, "parts_need_distinct_days"
        days = [fixed_day] if fixed_day is not None else [d for d in _schedulable_days(state.rooms) if d not in used_days]
        placement = _find(state, session, part["duration_min"], days)
        if placement is None:
            reason = _blocked_reason(state, session)
            _release(state, session, placements)
            return None, reason
        if split:
            placement["part_index"] = index
        state.add(session, placement["day"], placement["start"], placement["end"], placement["room_id"])
        used_days.append(placement["day"])
        placements.append(placement)
    return placements, None


def _release(state: _State, session: dict, placements: list) -> None:
    for placement in placements:
        state.remove(session, placement["day"], placement["start"], placement["end"], placement["room_id"])
    placements.clear()


def _improve(state: _State, sessions: list, placements: list, passes: int = 3) -> None:
    """Bounded deterministic polish: relocate a session only on a strict cost win."""
    index = {s["id"]: s for s in sessions}
    for _ in range(passes):
        moved = False
        for position, current in enumerate(placements):
            session = index[current["session_id"]]
            if len(_parts(session)) > 1:
                if _improve_split(state, session, placements):
                    moved = True
                continue
            state.remove(session, current["day"], current["start"], current["end"], current["room_id"])
            best = current
            for day in SCHEDULABLE_DAYS:
                for option in _candidates(state, session, day):
                    if _rank(state, session, option) < _rank(state, session, best):
                        best = option
            state.add(session, best["day"], best["start"], best["end"], best["room_id"])
            if best is not current:
                placements[position] = best
                moved = True
        if not moved:
            return


def _improve_split(state: _State, session: dict, placements: list) -> bool:
    """Try re-placing a split session jointly: remove every part, place again,
    keep the new layout only on a strict cost win, else restore the old one."""
    current = [p for p in placements if p["session_id"] == session["id"]]
    if not current:
        return False
    before = sorted(_rank(state, session, p) for p in current)
    for placement in current:
        state.remove(session, placement["day"], placement["start"], placement["end"], placement["room_id"])
    fresh, reason = _place_session(state, session)
    if fresh is None:
        for placement in current:  # re-place failed: put the old layout back
            state.add(session, placement["day"], placement["start"], placement["end"], placement["room_id"])
        return False
    after = sorted(_rank(state, session, p) for p in fresh)
    if after < before:
        placements[:] = [p for p in placements if p["session_id"] != session["id"]] + fresh
        return True
    _release(state, session, fresh)  # no win: drop the trial, restore the old layout
    for placement in current:
        state.add(session, placement["day"], placement["start"], placement["end"], placement["room_id"])
    return False


def _blocked_reason(state: _State, session: dict) -> str:
    """Best available explanation for an unplaced session (A4 renders this detail)."""
    for room_id in state.room_order:
        reason = state.room_fit(session, room_id)
        if reason is not None:
            return reason
    group = session.get("windows_group")
    if not any(
        any_slot_open(state.rooms[room_id]["windows"], group, session["duration_min"])
        for room_id in state.room_order
    ):
        return "window_violation"
    return "free_slot"


def _mock_note(state: _State, session: dict) -> str:
    """Flag MOCK-derived failures so nobody reads them as official lab timings."""
    if any(has_mock(state.rooms[room_id]["windows"]) for room_id in state.room_order):
        return MOCK_NOTE
    return ""


def _public(placement: dict) -> dict:
    public = {key: placement[key] for key in _ASSIGNMENT_KEYS if key not in ("start", "end")}
    public["start"] = to_hhmm(placement["start"])
    public["end"] = to_hhmm(placement["end"])
    if "part_index" in placement:
        # A2 S6: only multi-part sessions carry this key, so single-block goldens hold.
        public["part_index"] = placement["part_index"]
    return public


def solve(request: dict) -> dict:
    """Place every session for the week. Raises ContractError on payload drift."""
    payload = normalize_request(request)  # gate: drift raises before any placement work
    ordered_sessions = _ordered(payload["sessions"])
    hook = _ORDER_HOOK.get()  # 8.5: None by default — the frozen order, untouched
    if hook is not None:
        ordered_sessions = hook(payload["sessions"], ordered_sessions)

    # Warm-start: pre-place any sessions with provided initial placements
    warm_started = 0
    warm_starts = payload.get("warm_starts", [])
    if warm_starts:
        warm_map = {p["session_id"]: p for p in warm_starts if "session_id" in p}
        state = _State(payload)
        placements: list = []
        conflicts: list = []

        placed_sessions = set()
        for session in ordered_sessions:
            if session["id"] in warm_map:
                ws = warm_map[session["id"]]
                parts = _parts(session)
                if len(parts) == 1:
                    if state.can_place(session, ws["day"], ws["start"], ws["end"], ws["room_id"]) is None:
                        placement = {
                            "session_id": session["id"],
                            "day": ws["day"],
                            "start": ws["start"],
                            "end": ws["end"],
                            "room_id": ws["room_id"],
                        }
                        state.add(session, ws["day"], ws["start"], ws["end"], ws["room_id"])
                        placements.append(placement)
                        placed_sessions.add(session["id"])
                        warm_started += 1
                        continue

        for session in ordered_sessions:
            if session["id"] in placed_sessions:
                continue
            session_placements, reason = _place_session(state, session)
            if session_placements is None:
                conflicts.append(
                    {
                        "code": "unplaced_session",
                        "session_id": session["id"],
                        "detail": f"no free slot this week; first blocker: {reason}{_mock_note(state, session)}",
                    }
                )
                continue
            placements.extend(session_placements)

        _improve(state, payload["sessions"], placements)
        index = {s["id"]: s for s in payload["sessions"]}
        conflicts.extend(repair.apply_requests(state, index, placements, payload["change_requests"]))

        result = {"assignments": [_public(p) for p in placements], "conflicts": conflicts, "score": 0}
        result["score"] = score.total(request, result)
        result["warm_started"] = warm_started
        return result

    state = _State(payload)
    placements: list = []
    conflicts: list = []
    for session in ordered_sessions:
        session_placements, reason = _place_session(state, session)
        if session_placements is None:
            conflicts.append(
                {
                    "code": "unplaced_session",
                    "session_id": session["id"],
                    "detail": f"no free slot this week; first blocker: {reason}{_mock_note(state, session)}",
                }
            )
            continue
        placements.extend(session_placements)
    _improve(state, payload["sessions"], placements)
    # Requests run last: a teacher-requested swap is never polished away afterwards.
    index = {s["id"]: s for s in payload["sessions"]}
    conflicts.extend(repair.apply_requests(state, index, placements, payload["change_requests"]))
    result = {"assignments": [_public(p) for p in placements], "conflicts": conflicts, "score": 0}
    # S9: the score is counted back off the public result, so the number A5 diffs
    # can always be re-derived by A4 from what was stored.
    result["score"] = score.total(request, result)
    return result


# A2 S13 — solver state checkpointing

_solver_snapshots: dict = {}


def checkpoint(name: str, request: dict) -> None:
    """Snapshot solver request state for later restoration.

    Stores a copy of the request dict and soft-parameter values so that
    profiling/benchmark workflows can restore the exact state without
    re-reading from the caller.

    Args:
        name: snapshot key (e.g. "profile-42-small")
        request: the solver request dict to checkpoint
    """
    import copy
    from solver import soft
    _solver_snapshots[name] = {
        "request": copy.deepcopy(request),
        "home_strength": soft.home_weight(),
        "timestamp": __import__("time").time(),
    }


def restore_checkpoint(name: str) -> dict:
    """Restore a previously checkpointed solver request.

    Args:
        name: the snapshot key from a prior `checkpoint` call

    Returns:
        The stored request dict

    Raises:
        KeyError if no checkpoint exists under that name
    """
    if name not in _solver_snapshots:
        raise KeyError(f"no solver checkpoint named {name!r}")
    from solver import soft
    snap = _solver_snapshots[name]
    soft.set_home_strength(snap["home_strength"])
    return snap["request"]


def list_checkpoints() -> list:
    """Return names of all active solver checkpoints."""
    return list(_solver_snapshots.keys())


def solve_pareto(request: dict, weight_profiles: list = None) -> dict:
    """Generate a Pareto frontier of solutions across multiple weight profiles.

    Runs `solve()` for each weight profile, returning non-dominated solutions.
    A solution A dominates B if A has fewer conflicts AND lower score, or equal
    on one and better on the other.

    Args:
        request: solver request dict (same as `solve`)
        weight_profiles: list of weight dicts, e.g. [{"home_strength": 0.5}, {"home_strength": 4.0}]
                         If None, uses a default spread of home_strength values.

    Returns:
        {solutions: [...], pareto_front: [...], dominated: [...]}
    """
    from solver import soft

    if weight_profiles is None:
        weight_profiles = [
            {"home_strength": 0.0},
            {"home_strength": 0.5},
            {"home_strength": 1.0},
            {"home_strength": 2.0},
            {"home_strength": 4.0},
        ]

    solutions = []
    original_strength = soft.home_weight()

    try:
        for profile in weight_profiles:
            if "home_strength" in profile:
                soft.set_home_strength(profile["home_strength"])

            result = solve(request)
            solutions.append({
                "weights": profile,
                "score": result["score"],
                "conflicts": len(result["conflicts"]),
                "placed": len(result["assignments"]),
            })
    finally:
        soft.set_home_strength(original_strength)

    # Compute Pareto front (non-dominated solutions)
    pareto_front = []
    dominated = []
    for i, sol_i in enumerate(solutions):
        dominated_j = False
        for j, sol_j in enumerate(solutions):
            if i != j:
                # j dominates i if j is better or equal on all metrics and strictly better on one
                if (sol_j["conflicts"] <= sol_i["conflicts"] and
                    sol_j["score"] <= sol_i["score"] and
                    (sol_j["conflicts"] < sol_i["conflicts"] or sol_j["score"] < sol_i["score"])):
                    dominated_j = True
                    break
        if dominated_j:
            dominated.append(sol_i)
        else:
            pareto_front.append(sol_i)

    return {
        "solutions": solutions,
        "pareto_front": pareto_front,
        "dominated": dominated,
    }
