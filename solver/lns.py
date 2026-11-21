"""Phase 8.4 — large-neighborhood search (LNS) on top of the heuristic.

Seed = the heuristic solution. Each pass DESTROYS one window (a day, a
department, or a room type — rotated deterministically) and re-optimizes
exactly that window with the CP-SAT engine while every other placement is
frozen into `fixed_assignments`. A round's result is kept only on a strict
win — fewer conflicts first, then a lower score — so the output never
regresses against its own seed, and the heuristic goldens are untouched by
construction (the default path never calls this module).

SCHED_LNS_PASSES (default 0 = off) bounds the rounds. The window re-solve
reads the same engine knobs as any CP-SAT run — most importantly
SCHED_CPSAT_FULL_OBJECTIVE (8.2), which is what makes the re-optimization
worth more than the heuristic's own bounded polish.

Change requests are NOT re-applied inside a window: the seed already applied
them (solver.solve runs repair.apply_requests last), and re-applying against
a sub-request whose other sessions are absent would manufacture spurious
no-target conflicts.
"""
from __future__ import annotations

import os

from solver.cpsat_engine import solve_feasibility
from solver.grid import to_minutes
from solver.score import total as score_total
from solver.solver import solve
from solver.types import normalize_request

LNS_PASSES_ENV = "SCHED_LNS_PASSES"
_ROOM_TYPES = ("theory", "lab")


def configured_passes() -> int:
    raw = os.environ.get(LNS_PASSES_ENV, "").strip()
    if not raw:
        return 0
    try:
        value = int(raw)
    except ValueError:
        return 0
    return max(0, value)


def _public_rows(placements: list) -> list:
    rows = []
    for row in placements:
        rows.append({"session_id": row["session_id"], "day": row["day"],
                     "start": row["start"], "end": row["end"], "room_id": row["room_id"]})
    return rows


def _window_keys(payload: dict) -> list:
    """Deterministic rotation: days, then departments, then room types."""
    keys = [( "day", day) for day in sorted({
        day for room in payload["rooms"] for window in room["windows"] for day in window["days"]})]
    keys += [("dept", dept) for dept in sorted({s["dept"] for s in payload["sessions"] if s.get("dept")})]
    keys += [("room_type", room_type) for room_type in _ROOM_TYPES]
    return keys


def _in_window(row: dict, session: dict, rooms: dict, key) -> bool:
    kind, value = key
    if kind == "day":
        return row["day"] == value
    if kind == "dept":
        return session.get("dept") == value
    return rooms[row["room_id"]]["type"] == value


def solve_lns(request: dict, passes: int | None = None) -> dict:
    """Heuristic seed + bounded CP-SAT window re-optimization. Frozen contract
    shape: {assignments[], conflicts[], score} (+ `lns_rounds` provenance)."""
    if passes is None:
        passes = configured_passes()
    seed = solve(request)
    if passes <= 0:
        return seed

    payload = normalize_request(request)
    sessions_index = {s["id"]: s for s in payload["sessions"]}
    rooms_map = {room["id"]: room for room in payload["rooms"]}
    keys = _window_keys(payload)

    best_rows = list(seed["assignments"])  # public rows: HH:MM strings
    best_conflicts = list(seed["conflicts"])
    best_result = {"assignments": best_rows, "conflicts": best_conflicts, "score": seed["score"]}
    best_score = seed["score"]

    rounds = 0
    for index in range(passes):
        key = keys[index % len(keys)] if keys else None
        if key is None:
            break
        window_ids = set()
        fixed = []
        for row in best_rows:
            session = sessions_index[row["session_id"]]
            row_minutes = dict(row, start=to_minutes(row["start"]), end=to_minutes(row["end"]))
            if _in_window(row_minutes, session, rooms_map, key):
                window_ids.add(session["id"])
            else:
                fixed.append({"day": row_minutes["day"], "start": row_minutes["start"],
                              "end": row_minutes["end"], "room_id": row_minutes["room_id"],
                              "teacher_id": session.get("teacher_id"),
                              "section_ids": session["section_ids"]})
        if not window_ids:
            continue
        sub_request = {
            "sessions": [dict(payload["sessions"][i]) for i, s in enumerate(payload["sessions"])
                         if s["id"] in window_ids],
            "rooms": payload["rooms"],
            "change_requests": [],
            "fixed_assignments": fixed,
        }
        window_result = solve_feasibility(sub_request)
        rounds += 1
        merged = [row for row in best_rows if row["session_id"] not in window_ids]
        merged.extend(window_result["assignments"])
        # Seed conflicts outside the window carry over (request rejections,
        # unplaced sessions the window never touched); the window speaks for
        # its own sessions.
        carried = [c for c in best_conflicts
                   if c.get("session_id") is None or c["session_id"] not in window_ids]
        merged_conflicts = carried + list(window_result["conflicts"])
        merged_result = {"assignments": merged, "conflicts": merged_conflicts}
        merged_result["score"] = score_total(request, merged_result)
        window_placed = len(window_ids) - sum(
            1 for c in window_result["conflicts"] if c["code"] == "unplaced_session")
        # Strict win only: never fewer placements, never more conflicts, and a
        # real score drop — otherwise the seed placement of the window stays.
        if (window_placed == len(window_ids)
                and len(merged_conflicts) <= len(best_conflicts)
                and merged_result["score"] < best_score):
            best_rows = merged
            best_conflicts = merged_conflicts
            best_score = merged_result["score"]

    return {"assignments": best_rows, "conflicts": best_conflicts,
            "score": best_score, "lns_rounds": rounds}
