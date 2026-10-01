"""A2 S9 — scoring. `score` is a penalty: 0 is a perfect week, higher is worse.

Weights are declared here so goldens (A5) and the explain output (A4) read the
same numbers. Change-request rejections are deliberately not scored — a rejected
teacher request says nothing about timetable quality; it is reported as a
conflict instead.
"""

from __future__ import annotations

from solver import soft
from solver.grid import idle_slots, to_minutes
from solver.types import normalize_request, resources

UNPLACED_SESSION = 1000
WEIGHTS = {
    "unplaced_session": UNPLACED_SESSION,
    "gap_slot": soft.GAP_SLOT,
    "home_mismatch": soft.HOME_MISMATCH,
}


def breakdown(request: dict, result: dict) -> dict:
    """Penalty components of one solve result, counted from the public result only."""
    payload = normalize_request(request)
    index = {s["id"]: s for s in payload["sessions"]}
    rooms = {room["id"]: room for room in payload["rooms"]}

    busy: dict = {}
    home_mismatches = 0
    for assignment in result["assignments"]:
        session = index[assignment["session_id"]]
        start, end = to_minutes(assignment["start"]), to_minutes(assignment["end"])
        for kind, key in resources(session, assignment["room_id"]):
            busy.setdefault((kind, key, assignment["day"]), []).append((start, end))
        home_mismatches += 1 if soft.home_cost(session, rooms[assignment["room_id"]]) else 0

    components = {
        "unplaced_session": sum(1 for c in result["conflicts"] if c["code"] == "unplaced_session"),
        "gap_slot": sum(idle_slots(blocks) for blocks in busy.values()),
        "home_mismatch": home_mismatches,
    }
    components["penalty"] = sum(count * WEIGHTS[name] for name, count in components.items())
    return components


def total(request: dict, result: dict) -> int:
    return breakdown(request, result)["penalty"]
