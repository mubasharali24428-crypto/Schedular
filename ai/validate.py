"""A4 S6 — validate and explain a solver result before anything is said about it.

The assistant is only allowed to talk about a result that passes `validate_result`.
That matters because a confident sentence about a broken result is the failure mode
of this whole lane: better to answer "I cannot read this result" than to invent a
timetable.

Explanations stay generic (`code` + `detail` come from the payload) rather than
keeping a second copy of the conflict vocabulary — the lane that mints a code owns
its wording.

Note on provenance: the assignment/conflict entry shapes are A2's *proposed*
shapes, not A0-stamped contract yet, so this module validates against the proposal
and will need a one-line update if A0 changes it.
"""

from __future__ import annotations

import re

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
RESULT_KEYS = ("assignments", "conflicts", "score")
ASSIGNMENT_KEYS = ("session_id", "day", "start", "end", "room_id")
CONFLICT_KEYS = ("code", "session_id", "detail")


def _minutes(hhmm: str) -> int:
    hour, minute = hhmm.split(":")
    return int(hour) * 60 + int(minute)


def _assignment_problems(assignment, index: int) -> list:
    problems: list = []
    if not isinstance(assignment, dict):
        return [f"assignment {index} is not a dict"]
    for key in ASSIGNMENT_KEYS:
        if key not in assignment:
            problems.append(f"assignment {index} missing {key}")
    # Presence is not enough: `room_id: None` used to slip through and would render
    # as a placement in no room at all.
    for key in ("session_id", "room_id"):
        if key in assignment and (not isinstance(assignment[key], str) or not assignment[key]):
            problems.append(f"assignment {index} {key} must be a non-empty string")
    if "part_index" in assignment and not isinstance(assignment["part_index"], int):
        problems.append(f"assignment {index} part_index must be an int")
    day = assignment.get("day")
    if not isinstance(day, int) or isinstance(day, bool) or not 0 <= day <= 6:
        problems.append(f"assignment {index} day {day!r} is not 0-6")
    start, end = assignment.get("start"), assignment.get("end")
    if not (isinstance(start, str) and TIME_RE.match(start)):
        problems.append(f"assignment {index} start {start!r} is not HH:MM")
    elif not (isinstance(end, str) and TIME_RE.match(end)):
        problems.append(f"assignment {index} end {end!r} is not HH:MM")
    elif _minutes(start) >= _minutes(end):
        problems.append(f"assignment {index} ends at or before it starts")
    return problems


def _conflict_problems(conflict, index: int) -> list:
    if not isinstance(conflict, dict):
        return [f"conflict {index} is not a dict"]
    problems = [f"conflict {index} missing {key}" for key in CONFLICT_KEYS if key not in conflict]
    if not isinstance(conflict.get("code"), str) or not conflict.get("code"):
        problems.append(f"conflict {index} code must be a non-empty string")
    return problems


def validate_result(result) -> dict:
    """{ok, problems} — structural checks only, no opinion about timetable quality."""
    if not isinstance(result, dict):
        return {"ok": False, "problems": ["result is not a dict"]}
    problems: list = []
    for key in RESULT_KEYS:
        if key not in result:
            problems.append(f"result missing {key}")
    if problems:
        return {"ok": False, "problems": problems}

    assignments = result["assignments"]
    conflicts = result["conflicts"]
    if not isinstance(assignments, list):
        problems.append("assignments must be a list")
        assignments = []
    if not isinstance(conflicts, list):
        problems.append("conflicts must be a list")
        conflicts = []
    score = result["score"]
    if not isinstance(score, int) or isinstance(score, bool) or score < 0:
        problems.append(f"score {score!r} must be a non-negative int")

    for index, assignment in enumerate(assignments):
        problems.extend(_assignment_problems(assignment, index))
    for index, conflict in enumerate(conflicts):
        problems.extend(_conflict_problems(conflict, index))

    seen: set = set()
    for assignment in assignments:
        if not isinstance(assignment, dict):
            continue
        key = (assignment.get("session_id"), assignment.get("part_index", 0))
        if key in seen:
            problems.append(f"duplicate placement for {key[0]} part {key[1]}")
        seen.add(key)

    busy: dict = {}
    for assignment in assignments:
        if not isinstance(assignment, dict) or not TIME_RE.match(str(assignment.get("start", ""))):
            continue
        slot = (assignment.get("room_id"), assignment.get("day"))
        window = (_minutes(assignment["start"]), _minutes(assignment["end"]))
        for other in busy.get(slot, ()):
            if window[0] < other[1] and other[0] < window[1]:
                problems.append(f"room {slot[0]} double-booked on day {slot[1]}")
        busy.setdefault(slot, []).append(window)
    return {"ok": not problems, "problems": problems}


def explain_result(result, session_labels: dict | None = None) -> list:
    """Teacher-facing lines. Refuses to explain a result that does not validate."""
    verdict = validate_result(result)
    if not verdict["ok"]:
        return [f"I cannot read this result: {verdict['problems'][0]}"]
    labels = session_labels or {}
    lines = [f"{len(result['assignments'])} class(es) placed, {len(result['conflicts'])} conflict(s), score {result['score']}."]
    for assignment in result["assignments"]:
        session_id = assignment["session_id"]
        label = labels.get(session_id, session_id)
        part = f" (part {assignment['part_index'] + 1})" if "part_index" in assignment else ""
        lines.append(f"{label}{part}: day {assignment['day']} {assignment['start']}-{assignment['end']} in {assignment['room_id']}.")
    for conflict in result["conflicts"]:
        who = labels.get(conflict["session_id"], conflict["session_id"])
        prefix = f"request {conflict['request_id']}" if "request_id" in conflict else "placement"
        lines.append(f"Conflict on {who} ({prefix}): {conflict['code']} - {conflict['detail']}.")
    return lines
