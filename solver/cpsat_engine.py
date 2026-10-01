"""A2 S11-P10 (E1) — CP-SAT feasibility skeleton (pure dicts, no Django).
Overlap-only (room/teacher/section); E2 owns the rest. engine="cpsat" only."""

from __future__ import annotations

from ortools.sat.python import cp_model

from solver.grid import SLOT_MIN, _schedulable_days, start_times, to_hhmm
from solver.score import total as score_total
from solver.types import normalize_request, resources

NUM_WORKERS = 1  # D3: one worker + fixed seed + stable order => deterministic
RANDOM_SEED = 20260930
MAX_TIME_S = 10.0


def solve_feasibility(request: dict) -> dict:
    """Place blocks overlap-free; unplaced blocks become `unplaced_session`."""
    payload = normalize_request(request)  # drift raises before any model work
    rooms = [room["id"] for room in payload["rooms"]]
    days = _schedulable_days({room["id"]: room for room in payload["rooms"]})
    blocks = sorted(payload["sessions"], key=lambda s: s["id"])
    model = cp_model.CpModel()
    pick, cover = [], {}  # (session, cands); (kind, key, day, slot) -> [vars]
    for i, session in enumerate(blocks):
        cands = []
        for day in days:
            for start in start_times(session["duration_min"]):
                end = start + session["duration_min"]
                for room_id in rooms:
                    var = model.NewBoolVar(f"b{i}-{room_id}-{day}-{start}")
                    cands.append((var, room_id, day, start, end))
                    for slot in range(start, end, SLOT_MIN):
                        for kind, key in resources(session, room_id):
                            cover.setdefault((kind, key, day, slot), []).append(var)
        model.AddAtMostOne(var for var, *_ in cands)  # empty (rooms=[]) -> trivially true
        pick.append((session, cands))
    for lits in cover.values():
        model.AddAtMostOne(lits)
    model.Maximize(sum(var for _, cands in pick for var, *_ in cands))
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = NUM_WORKERS
    solver.parameters.random_seed = RANDOM_SEED
    solver.parameters.max_time_in_seconds = MAX_TIME_S
    ok = solver.Solve(model) in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    assignments, conflicts = [], []
    for session, cands in pick:
        hit = next((c[1:] for c in cands if ok and solver.Value(c[0])), None)
        if hit is None:
            conflicts.append({"code": "unplaced_session", "session_id": session["id"],
                              "detail": "no overlap-free slot (E1 models overlaps only)"})
        else:
            room_id, day, start, end = hit
            assignments.append({"session_id": session["id"], "day": day, "start": to_hhmm(start),
                                "end": to_hhmm(end), "room_id": room_id})
    result = {"assignments": assignments, "conflicts": conflicts, "score": 0}
    result["score"] = score_total(request, result)
    return result
