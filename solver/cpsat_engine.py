"""A2 S11-P11 (E2) — CP-SAT full model (pure dicts, no Django).

Hard filters (capacity incl merged +10%, room type, required features, windows/group,
grid) + splits (atomic, distinct days) + merges (buffered capacity, atomic single
block); soft objective mirrors home-dept only — gap term omitted: idle-slot gaps are
order-dependent and need quadratic/order vars (>60 lines); see soft.GAP_SLOT delta.
The phase-3 soft terms (gap/waste/room-moves/buffer/availability) rank in the
heuristic placement_cost only, same as the gap term before them.
engine="cpsat" only; workers=1 + seed + stable order (D3).
"""

from __future__ import annotations

import os

from ortools.sat.python import cp_model

from solver.grid import SLOT_MIN, _schedulable_days, start_times, to_hhmm, to_minutes
from solver.repair import apply_requests
from solver.score import total as score_total
from solver import soft
from solver.soft import (BUFFER_KEY, BUFFER_PENALTY, DAILY_CAP_KEY, DAILY_CAP_PENALTY,
                         GAP_SLOT, ROOM_CHANGE, availability_cost, home_cost, waste_cost)
from solver.solver import _State
from solver.types import CAPACITY_BUFFER_PERCENT, normalize_request, resources
from solver.windows import allows as windows_allow

NUM_WORKERS = 1  # D3: one worker + fixed seed + stable order => deterministic
RANDOM_SEED = 20260930
MAX_TIME_S = 10.0
PLACE_VALUE = 100_000_000  # placement dominates any soft penalty below

# Phase 8 engine-advancement knobs (ROADMAP 8.1/8.3/8.2). All default to the frozen
# E2 posture: no hints, one worker, 10s cap, home-only objective — so the
# deterministic model and the promotion evidence are unchanged unless the
# operator exports the env var.
HINTS_ENV = "SCHED_CPSAT_HINTS"
WORKERS_ENV = "SCHED_CPSAT_WORKERS"
MAX_TIME_ENV = "SCHED_CPSAT_MAX_S"
FULL_OBJECTIVE_ENV = "SCHED_CPSAT_FULL_OBJECTIVE"
MAX_WORKERS = 8  # 8.3: sized to the box; clamped so a stray value cannot fork threads wildly
SOFT_SCALE = 1_000_000  # one soft-cost unit; keeps soft > day > start > room tiebreaks
FULL_PLACE_VALUE = 1_000_000_000  # waste terms can exceed the default headroom
DAY_END_MIN = 18 * 60
_NO_BLOCK_MIN = 25 * 60  # sentinel "no start" above every grid start

_TRUTHY = ("1", "true", "yes", "on")


def hints_enabled() -> bool:
    """8.1: accept the heuristic's placements as CP-SAT solution hints."""
    return os.environ.get(HINTS_ENV, "").strip().lower() in _TRUTHY


def full_objective_enabled() -> bool:
    """8.2: mirror every soft term, not only home_cost."""
    return os.environ.get(FULL_OBJECTIVE_ENV, "").strip().lower() in _TRUTHY


def configured_workers() -> int:
    """8.3: parallel search. Default stays NUM_WORKERS=1 (determinism D3)."""
    raw = os.environ.get(WORKERS_ENV, "").strip()
    if not raw:
        return NUM_WORKERS
    try:
        value = int(raw)
    except ValueError:
        return NUM_WORKERS
    return max(1, min(value, MAX_WORKERS))


def configured_max_time() -> float:
    raw = os.environ.get(MAX_TIME_ENV, "").strip()
    if not raw:
        return MAX_TIME_S
    try:
        value = float(raw)
    except ValueError:
        return MAX_TIME_S
    return value if value > 0 else MAX_TIME_S


def _need(session: dict) -> int:
    strength = session["combined_strength"]
    if session.get("is_merged"):
        return strength + -(-(strength * CAPACITY_BUFFER_PERCENT) // 100)
    return strength


def _mirror_stateful_terms(model: cp_model.CpModel, payload: dict, cand_rows: list) -> list:
    """8.2: soft terms that depend on what ELSE is placed, as linear variables.

    (Per-candidate terms — home, waste, availability — ride the candidate
    penalty directly.) Parity with the heuristic's placement_cost:

    * gap — the incremental `gap_delta`s of a finished week sum to exactly the
      total idle slots per (resource, day), and idle = span - covered. One
      bounded var per (resource, day); the objective pushes it to the true
      span minus covered, so no max/min reification is needed.
    * room-change / buffer — exactly one cost per unordered teacher-day pair.
    * daily-cap — mirrored at FINAL-state semantics: one overrun var per
      (teacher, day). The heuristic's incremental sum counts early overrun
      repeatedly, which the rule text does not intend; the final-state var is
      the honest reading. Not scored by score.total either way.
    """
    weights = soft.runtime_weights()
    terms: list = []

    # Fixed rows participate in every stateful term — the heuristic's busy maps
    # are seeded from them (fixed minutes count toward the cap, a fixed block is
    # a room-change/buffer neighbour). Their var is None: always placed.
    fixed_rows = [(row, None, row["day"], row["start"], row["end"], row["room_id"])
                  for row in payload["fixed_assignments"]]

    cap = weights[DAILY_CAP_KEY]
    if isinstance(cap, int) and cap > 0:
        over_by_teacher: dict = {}
        for session, var, day, start, end, _room_id in cand_rows:
            teacher = session.get("teacher_id")
            if teacher:
                over_by_teacher.setdefault((teacher, day), []).append((var, (end - start) // SLOT_MIN))
        for _row, _var, day, start, end, _room_id in fixed_rows:
            teacher = _row.get("teacher_id")
            if teacher:
                over_by_teacher.setdefault((teacher, day), []).append((None, (end - start) // SLOT_MIN))
        for (teacher, day), entries in sorted(over_by_teacher.items()):
            slots = sum(var * per for var, per in entries if var is not None)
            slots += sum(per for var, per in entries if var is None)  # fixed minutes
            over = model.NewIntVar(0, 24, f"capovr-{teacher}-{day}")
            model.Add(over >= slots - cap // SLOT_MIN)
            terms.append((over, int(DAILY_CAP_PENALTY * SOFT_SCALE)))

    gap_weight = weights["gap_strength"]
    if gap_weight:
        groups: dict = {}
        for session, var, day, start, end, room_id in cand_rows:
            for kind, key in resources(session, room_id):
                g = groups.setdefault((kind, key, day),
                                      {"ends": [], "starts": [], "cov": [],
                                       "f_ends": [], "f_starts": [], "f_cov": 0})
                g["ends"].append((end, var))
                g["starts"].append((start, var))
                g["cov"].append((end - start, var))
        for row in payload["fixed_assignments"]:
            keys = [("room", row["room_id"])]
            if row.get("teacher_id"):
                keys.append(("teacher", row["teacher_id"]))
            keys.extend(("section", section) for section in row["section_ids"])
            for key_kind, key_key in keys:
                g = groups.setdefault((key_kind, key_key, row["day"]),
                                      {"ends": [], "starts": [], "cov": [],
                                       "f_ends": [], "f_starts": [], "f_cov": 0})
                g["f_ends"].append(row["end"])
                g["f_starts"].append(row["start"])
                g["f_cov"] += row["end"] - row["start"]
        for (kind, key, day), g in sorted(groups.items()):
            span_end = model.NewIntVar(0, DAY_END_MIN, f"gapend-{kind}-{key}-{day}")
            span_start = model.NewIntVar(0, _NO_BLOCK_MIN, f"gapstart-{kind}-{key}-{day}")
            for end, var in g["ends"]:
                model.Add(span_end >= end * var)
            for fixed_end in g["f_ends"]:
                model.Add(span_end >= fixed_end)
            for start, var in g["starts"]:
                model.Add(span_start <= (start - _NO_BLOCK_MIN) * var + _NO_BLOCK_MIN)
            for fixed_start in g["f_starts"]:
                model.Add(span_start <= fixed_start)
            covered = sum(minutes * var for minutes, var in g["cov"]) + g["f_cov"]
            idle = model.NewIntVar(0, 48, f"gapidle-{kind}-{key}-{day}")
            model.Add(idle * SLOT_MIN >= span_end - span_start - covered)
            terms.append((idle, int(GAP_SLOT * gap_weight * SOFT_SCALE)))

    by_teacher: dict = {}
    for session, var, day, start, end, room_id in cand_rows:
        teacher = session.get("teacher_id")
        if teacher:
            by_teacher.setdefault((teacher, day), []).append((start, end, room_id, var))
    for _row, var, day, start, end, room_id in fixed_rows:
        teacher = _row.get("teacher_id")
        if teacher:
            by_teacher.setdefault((teacher, day), []).append((start, end, room_id, var))

    def _pair_cost(rows, name, fires, coefficient):
        """One cost var per unordered pair that fires; a fixed side (var None)
        is always placed, so the cost rides the free side alone."""
        for (teacher, day), entries in sorted(rows.items()):
            for s1, e1, r1, v1 in entries:
                for s2, e2, r2, v2 in entries:
                    if not fires(s1, e1, r1, s2, e2, r2):
                        continue
                    if v1 is None and v2 is None:
                        continue  # both fixed: constant, no optimization influence
                    cost = model.NewIntVar(0, 1, f"{name}-{teacher}-{day}-{s1}-{s2}")
                    if v1 is None:
                        model.Add(cost >= v2)
                    elif v2 is None:
                        model.Add(cost >= v1)
                    else:
                        model.Add(cost >= v1 + v2 - 1)
                    terms.append((cost, coefficient))

    moves_weight = weights["room_moves_strength"]
    if moves_weight:
        _pair_cost(by_teacher, "mv",
                   lambda s1, e1, r1, s2, e2, r2: e2 == s1 and r2 != r1,
                   int(ROOM_CHANGE * moves_weight * SOFT_SCALE))

    buffer_min = weights[BUFFER_KEY]
    if isinstance(buffer_min, int) and buffer_min > 0:
        _pair_cost(by_teacher, "buf",
                   lambda s1, e1, r1, s2, e2, r2: s2 >= e1 and s2 - e1 < buffer_min,
                   int(BUFFER_PENALTY * SOFT_SCALE))

    return terms


def solve_feasibility(request: dict) -> dict:
    """Full-model placement (E2; name kept for E0/E1 compat): hard-filtered cands."""
    payload = normalize_request(request)  # drift raises before any model work
    fixed_state = _State(payload)
    rooms_map = {room["id"]: room for room in payload["rooms"]}
    room_ids = [room["id"] for room in payload["rooms"]]  # payload order = heuristic room_order
    days = _schedulable_days(rooms_map)
    sessions = sorted(payload["sessions"], key=lambda s: s["id"])
    model = cp_model.CpModel()
    pick, cover, profits = [], {}, []
    hint_index: dict = {}  # 8.1: (session_id, day, start, end, room_id) -> [vars]
    full = full_objective_enabled()  # 8.2: default off — frozen E2 objective
    place_value = FULL_PLACE_VALUE if full else PLACE_VALUE
    cand_rows: list = []  # (session, var, day, start, end, room_id) for the stateful terms
    for i, session in enumerate(sessions):
        parts = session.get("parts") or [{"duration_min": session["duration_min"], "day": None}]
        need = _need(session)
        per = []
        for p, part in enumerate(parts):
            dur = part["duration_min"]
            p_days = [part["day"]] if part.get("day") is not None else days
            cands = []
            for day in p_days:
                for start in start_times(dur):
                    end = start + dur
                    for ri, room_id in enumerate(room_ids):
                        room = rooms_map[room_id]
                        if room["capacity"] < need:
                            continue
                        if session.get("required_room_type") and room["type"] != session["required_room_type"]:
                            continue
                        needed = session.get("required_features") or []
                        if needed and not set(needed) <= set(room.get("features") or []):
                            continue  # P3 (3.7): feature match is hard in both engines
                        if not windows_allow(room["windows"], day, start, end, session.get("windows_group")):
                            continue
                        if payload["fixed_assignments"] and fixed_state.can_place(
                                session, day, start, end, room_id) is not None:
                            continue
                        var = model.NewBoolVar(f"b{i}-{p}-{room_id}-{day}-{start}")
                        hint_index.setdefault((session["id"], day, start, end, room_id), []).append(var)
                        cand_rows.append((session, var, day, start, end, room_id))
                        # P25: home_cost already carries home_weight — single application point, both engines comparable.
                        # int(): CP-SAT takes integer coefficients only; fractional strengths stay deterministic.
                        penalty = int(home_cost(session, room) * SOFT_SCALE) + day * 100_000 + start * 128 + ri
                        if full:  # 8.2: per-candidate soft terms mirror soft.py
                            penalty += int(waste_cost(session, room)
                                           * soft.weight("waste_strength") * SOFT_SCALE)
                            penalty += availability_cost(session, day, start, end) * SOFT_SCALE
                        cands.append((var, room_id, day, start, end, penalty))
                        profits.append((var, penalty))
                        for slot in range(start, end, SLOT_MIN):
                            for kind, key in resources(session, room_id):
                                cover.setdefault((kind, key, day, slot), []).append(var)
            model.AddAtMostOne(var for var, *_ in cands)  # empty -> trivially true
            per.append(cands)
        if len(per) > 1:  # splits atomic: all parts placed or none (heuristic rollback)
            totals = [sum(var for var, *_ in cands) for cands in per]
            for other in totals[1:]:
                model.Add(totals[0] == other)
            for day in days:  # distinct days per session
                model.AddAtMostOne(var for cands in per for var, _, d, *_ in cands if d == day)
        pick.append((session, per))
    for lits in cover.values():
        model.AddAtMostOne(lits)
    if hints_enabled():  # 8.1: heuristic placements become search hints. Advisory
        # only — CP-SAT is free to ignore a hint, and rows that no candidate can
        # satisfy (illegal/fixed-clashing) are silently dropped.
        for row in payload["warm_starts"]:
            if not isinstance(row, dict):
                continue
            start, end = row.get("start"), row.get("end")
            if isinstance(start, str):
                start = to_minutes(start)
            if isinstance(end, str):
                end = to_minutes(end)
            for var in hint_index.get((row.get("session_id"), row.get("day"), start, end, row.get("room_id")), ()):
                model.AddHint(var, 1)
    extra_terms = _mirror_stateful_terms(model, payload, cand_rows) if full else []
    model.Maximize(sum(var * (place_value - penalty) for var, penalty in profits)
                   - sum(var * coeff for var, coeff in extra_terms))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = configured_workers()
    solver.parameters.random_seed = RANDOM_SEED
    solver.parameters.max_time_in_seconds = configured_max_time()
    ok = solver.Solve(model) in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    placements, conflicts = [], []
    for session, per in pick:
        hits = [next((c[1:5] for c in cands if ok and solver.Value(c[0])), None) for cands in per]
        if any(hit is None for hit in hits):  # atomic rollback; code stays frozen
            conflicts.append({"code": "unplaced_session", "session_id": session["id"],
                              "detail": "no feasible slot under capacity/type/windows/grid/overlap"})
        else:
            for idx, (room_id, day, start, end) in enumerate(hits):
                row = {"session_id": session["id"], "day": day, "start": start,
                       "end": end, "room_id": room_id}
                if len(per) > 1:
                    row["part_index"] = idx
                placements.append(row)
    index = {s["id"]: s for s in payload["sessions"]}  # repair parity: same order as heuristic
    state = _State(payload)
    for row in placements:
        state.add(index[row["session_id"]], row["day"], row["start"], row["end"], row["room_id"])
    conflicts.extend(apply_requests(state, index, placements, payload["change_requests"]))
    assignments = []
    for row in placements:
        public = {"session_id": row["session_id"], "day": row["day"], "start": to_hhmm(row["start"]),
                  "end": to_hhmm(row["end"]), "room_id": row["room_id"]}
        if "part_index" in row:
            public["part_index"] = row["part_index"]
        assignments.append(public)
    result = {"assignments": assignments, "conflicts": conflicts, "score": 0}
    result["score"] = score_total(request, result)
    return result
