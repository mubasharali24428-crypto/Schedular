"""A2 S9 — plain-language explanation of a solve result (A3/A4 render this).

Reads only the frozen result plus the request, so anything A4 shows can be
re-derived from stored data. No LLM, no prose the weights do not support.
"""

from __future__ import annotations

from solver import score
from solver.grid import DAY_NAMES
from solver.types import normalize_request


def explain(request: dict, result: dict) -> list:
    """One summary line, one line per placement, one line per conflict."""
    payload = normalize_request(request)
    index = {s["id"]: s for s in payload["sessions"]}
    rooms = {room["id"]: room for room in payload["rooms"]}
    components = score.breakdown(request, result)

    lines = [
        f"score {result['score']} (0 is a perfect week): "
        f"{components['unplaced_session']} unplaced x{score.UNPLACED_SESSION}, "
        f"{components['gap_slot']} idle 30-min gap(s) x{score.WEIGHTS['gap_slot']}, "
        f"{components['home_mismatch']} away-from-home-department seat(s) x{score.WEIGHTS['home_mismatch']}"
    ]
    for assignment in result["assignments"]:
        session = index[assignment["session_id"]]
        room = rooms[assignment["room_id"]]
        part = f" part {assignment['part_index'] + 1}" if "part_index" in assignment else ""
        lines.append(
            f"placed {session['id']}{part} ({session['course']}) {DAY_NAMES[assignment['day']]} "
            f"{assignment['start']}-{assignment['end']} in {assignment['room_id']} "
            f"[{room['type']}, home dept {room['home_dept']}]"
        )
    for conflict in result["conflicts"]:
        source = f"change request {conflict['request_id']}" if "request_id" in conflict else "placement"
        subject = conflict["session_id"] or "no session"
        lines.append(f"{conflict['code']} on {subject} ({source}): {conflict['detail']}")
    return lines
