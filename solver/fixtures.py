"""A2 test fixtures + assertions — deterministic, no random data (goldens prove)."""

from __future__ import annotations

from solver.grid import DAY_END_MIN, DAY_START_MIN, to_minutes
from solver.solver import solve


def session(session_id, duration_min=90, section_ids=("A",), combined_strength=60, course=None, **extra):
    payload = {
        "id": session_id,
        "course": course or f"course-{session_id}",
        "duration_min": duration_min,
        "section_ids": list(section_ids),
        "combined_strength": combined_strength,
    }
    payload.update(extra)
    return payload


def room(room_id, capacity=80, room_type="theory", home_dept="CSE", windows=(), **extra):
    payload = {
        "id": room_id,
        "erp_id": None,
        "capacity": capacity,
        "type": room_type,
        "home_dept": home_dept,
        "windows": [dict(w) for w in windows],
    }
    payload.update(extra)
    return payload


def change_request(request_id, teacher, **extra):
    payload = {"id": request_id, "teacher": teacher, "reason": "clash", "status": "pending"}
    payload.update(extra)
    return payload


def window(days=(0, 1, 2, 3, 4), start="11:00", end="14:00", applies_to="MOCK:freshers"):
    return {"days": list(days), "start": start, "end": end, "applies_to": applies_to}


def run(sessions, rooms, change_requests=()):
    request = {
        "sessions": list(sessions),
        "rooms": list(rooms),
        "change_requests": list(change_requests),
    }
    return solve(request), request


def double_bookings(assignments, sessions, key):
    """`key(session) -> [resource, ...]`; returns resources booked twice at once."""
    index = {s["id"]: s for s in sessions}
    busy: dict = {}
    hits = []
    for assignment in assignments:
        start, end = to_minutes(assignment["start"]), to_minutes(assignment["end"])
        for resource in key(index[assignment["session_id"]]):
            slot = (resource, assignment["day"])
            for other_start, other_end in busy.get(slot, ()):
                if start < other_end and other_start < end:
                    hits.append((resource, assignment["day"], assignment["session_id"]))
            busy.setdefault(slot, []).append((start, end))
    return hits


def sections_of(session_payload):
    return [("section", s) for s in session_payload["section_ids"]]


def assert_grid_sane(assignments):
    for assignment in assignments:
        start, end = to_minutes(assignment["start"]), to_minutes(assignment["end"])
        assert DAY_START_MIN <= start < end <= DAY_END_MIN, assignment
        assert 0 <= assignment["day"] <= 6, assignment


def assignments_of(result):
    return {a["session_id"]: a for a in result["assignments"]}


def codes(result):
    return sorted(c["code"] for c in result["conflicts"])


def request_conflicts(result):
    """Rejections that came from a ChangeRequest (they carry a request_id)."""
    return {c["request_id"]: c for c in result["conflicts"] if "request_id" in c}
