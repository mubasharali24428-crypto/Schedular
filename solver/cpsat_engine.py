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

from ortools.sat.python import cp_model

from solver.grid import SLOT_MIN, _schedulable_days, start_times, to_hhmm
from solver.repair import apply_requests
from solver.score import total as score_total
from solver.soft import home_cost
from solver.solver import _State
from solver.types import CAPACITY_BUFFER_PERCENT, normalize_request, resources
from solver.windows import allows as windows_allow

NUM_WORKERS = 1  # D3: one worker + fixed seed + stable order => deterministic
RANDOM_SEED = 20260930
MAX_TIME_S = 10.0
PLACE_VALUE = 100_000_000  # placement dominates any soft penalty below


def _need(session: dict) -> int:
    strength = session["combined_strength"]
    if session.get("is_merged"):
        return strength + -(-(strength * CAPACITY_BUFFER_PERCENT) // 100)
    return strength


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
                        # P25: home_cost already carries home_weight — single application point, both engines comparable.
                        # int(): CP-SAT takes integer coefficients only; fractional strengths stay deterministic.
                        penalty = int(home_cost(session, room) * 1_000_000) + day * 100_000 + start * 128 + ri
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
    model.Maximize(sum(var * (PLACE_VALUE - penalty) for var, penalty in profits))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = NUM_WORKERS
    solver.parameters.random_seed = RANDOM_SEED
    solver.parameters.max_time_in_seconds = MAX_TIME_S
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
