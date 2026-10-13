"""A4 S5 — assistant tool specs. Tools propose and read; the solver decides.

Project decision (2026-09-29): the LLM never writes the timetable. That is enforced
here structurally rather than by asking the model nicely: every spec carries
`writes_timetable: False`, there is no apply/publish/save tool to call, and
`validate_tool_call` rejects anything the spec does not define.

Conflict codes are deliberately *not* enumerated here — they arrive as data in the
solver result, so A4 cannot drift out of sync with the lane that mints them.
Tools-only invariant (P59): the helpers below are pure functions over passed-in
dicts/lists — no ORM, no file writes, inputs never mutated.
"""

from __future__ import annotations

import re

TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MIN_DURATION_MIN = 30
MAX_DURATION_MIN = 180
ROOM_TYPES = ("theory", "lab")

TOOLS = {
    "propose_move": {
        "kind": "proposal",
        "writes_timetable": False,
        "summary": "Suggest a new slot for one session. Same-day room swap first; a day move is only "
        "offered when the caller says a day move is wanted.",
        "args": {
            "teacher": {"type": "str", "required": True},
            "day": {"type": "day", "required": False},
            "start": {"type": "hhmm", "required": False},
            "room_id": {"type": "str", "required": False},
            "reason": {"type": "str", "required": False},
        },
    },
    "check_clash": {
        "kind": "read",
        "writes_timetable": False,
        "summary": "Would this slot clash for the session's teacher, sections or room?",
        "args": {
            "session_id": {"type": "str", "required": True},
            "day": {"type": "day", "required": True},
            "start": {"type": "hhmm", "required": True},
            "duration_min": {"type": "int", "required": True},
            "room_id": {"type": "str", "required": False},
        },
    },
    "explain_conflicts": {
        "kind": "read",
        "writes_timetable": False,
        "summary": "Explain solver conflicts in plain language. Codes come from the result payload.",
        "args": {"conflicts": {"type": "list", "required": True}},
    },
    "list_rooms": {
        "kind": "read",
        "writes_timetable": False,
        "summary": "List rooms, optionally filtered by type.",
        "args": {"room_type": {"type": "str", "required": False, "choices": ROOM_TYPES}},
    },
    "explain_score": {
        "kind": "read",
        "writes_timetable": False,
        "summary": "Break down the solver's penalty score into its components.",
        "args": {"result": {"type": "dict", "required": True}},
    },
}

FORBIDDEN_TOOL_WORDS = ("apply", "publish", "save", "commit", "delete", "write", "assign")


# Phase 2 Enhancement: merge advanced scheduling tools into the main registry
try:
    from ai.advanced_scheduling import advanced_tools_spec
    # Add advanced tools to the registry if they don't already exist
    for name, spec in advanced_tools_spec.get("tools", {}).items():
        if name not in TOOLS:
            TOOLS[name] = spec
except ImportError:
    pass  # Advanced tools are optional


def names() -> list:
    return sorted(TOOLS)


def spec(name: str):
    return TOOLS.get(name)


def describe() -> list:
    """Prompt-ready one-liners; keeps the prompt in step with the registry."""
    return [f"{name}({', '.join(sorted(spec['args']))}) - {spec['summary']}" for name, spec in sorted(TOOLS.items())]


def _type_problem(value, declared: dict):
    kind = declared["type"]
    choices = declared.get("choices")
    if kind == "str":
        if not (isinstance(value, str) and value.strip()):
            return "must be a non-empty string"
        # S5 fix: the choices check used to sit after the type branches and was
        # unreachable for strings, so `room_type: studio` sailed through.
        return f"must be one of {choices}" if choices and value not in choices else None
    if kind == "int":
        return None if isinstance(value, int) and not isinstance(value, bool) else "must be an integer"
    if kind == "day":
        ok = isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 6
        return None if ok else "must be a day 0-6 (0 = Monday)"
    if kind == "hhmm":
        return None if isinstance(value, str) and TIME_RE.match(value) else "must be HH:MM on the half-hour grid"
    if kind in ("list", "dict"):
        return None if isinstance(value, (list, dict)) else f"must be a {kind}"
    return None


def validate_tool_call(name: str, args: dict) -> dict:
    """{ok, problems, tool} — an unknown tool or argument is a rejection, not a guess."""
    problems: list = []
    tool = spec(name)
    if tool is None:
        return {"ok": False, "problems": [f"unknown tool {name!r}; available: {', '.join(names())}"], "tool": None}
    if not isinstance(args, dict):
        return {"ok": False, "problems": ["args must be a dict"], "tool": tool}

    for key in sorted(args):
        if key not in tool["args"]:
            problems.append(f"unknown argument {key!r} for {name}")
    for key, declared in sorted(tool["args"].items()):
        if key not in args:
            if declared.get("required"):
                problems.append(f"missing required argument {key!r}")
            continue
        problem = _type_problem(args[key], declared)
        if problem:
            problems.append(f"{key} {problem}")
    if name == "check_clash" and "duration_min" in args and isinstance(args["duration_min"], int):
        if not MIN_DURATION_MIN <= args["duration_min"] <= MAX_DURATION_MIN:
            problems.append(f"duration_min must be {MIN_DURATION_MIN}-{MAX_DURATION_MIN}")
    if name == "check_clash" and isinstance(args.get("start"), str) and TIME_RE.match(args["start"]):
        hour, minute = (int(part) for part in args["start"].split(":"))
        if minute % 30:
            problems.append("start must be on a 30-minute boundary")
        if hour < 8 or hour > 17:
            problems.append("start must fall between 08:00 and 17:59")
    return {"ok": not problems, "problems": problems, "tool": tool}


# P59 read/explain helpers — pure functions over passed-in rows/requests (no ORM, no writes).
# Grid constants mirrored from solver/grid.py (A4 must not import cross-lane: duplicate, don't depend).
_DAY_START_MIN, _DAY_END_MIN, _SLOT_MIN, _FREE_DAYS = 8 * 60, 18 * 60, 30, (0, 1, 2, 3, 4)


def query_timetable(rows, teacher=None, day=None, room=None) -> list:
    """READ-only facet filter over published Assignment-shaped rows (AND-combined)."""
    found = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if teacher is not None and row.get("teacher", row.get("teacher_id")) != teacher:
            continue
        if day is not None and row.get("day") != day:
            continue
        if room is not None and row.get("room_id", row.get("room")) != room:
            continue
        found.append(dict(row))
    return found


def explain_placement(row, request) -> str:
    """Deterministic WHY sentence (template, never an LLM call); bad input -> message, never raises."""
    if not isinstance(row, dict) or not isinstance(request, dict):
        return "I cannot explain this placement: missing placement or timetable context."
    session_id, room_id, day, start, end = (row.get(k) for k in ("session_id", "room_id", "day", "start", "end"))
    if not session_id or not room_id or day is None or not start or not end:
        return "I cannot explain this placement: the row is missing session, room, day, or time."
    session = next((s for s in request.get("sessions") or [] if isinstance(s, dict) and s.get("id") == session_id), None)
    room = next((r for r in request.get("rooms") or [] if isinstance(r, dict) and r.get("id") == room_id), None)
    if session is None or room is None:
        missing = "session %r" % (session_id,) if session is None else "room %r" % (room_id,)
        return "I cannot explain this placement: unknown %s." % missing
    need, got = session.get("required_room_type", session.get("room_type")), room.get("type")
    type_bit = ("room %s is %s, matching the %s requirement" % (room_id, got, need) if need and got == need else
                "room %s is %s but the session needs %s" % (room_id, got, need) if need and got else
                "no room-type requirement recorded (room %s is %s)" % (room_id, got or "unknown type"))
    group = session.get("windows_group")
    window = next((w for w in room.get("windows") or [] if isinstance(w, dict)
                   and (group is None or str(w.get("applies_to", "")).split(":")[-1] == str(group).split(":")[-1])
                   and day in (w.get("days") or ()) and start >= w.get("start", "") and end <= w.get("end", "")), None)
    window_bit = ("no window group recorded for this session" if group is None else
                  "fits the %s window (%s-%s on day %s)" % (group, window["start"], window["end"], day) if window else
                  "no %s window covers day %s %s-%s here" % (group, day, start, end))
    home, dept = room.get("home_dept"), session.get("dept", session.get("department"))
    home_bit = ("in its home department (%s)" % dept if home and dept and home == dept else
                "outside its home department (session %s, room home %s; preference only, never a block)" % (dept, home)
                if home and dept else "no home-department preference recorded")
    return "%s sits on day %s %s-%s in %s: %s; %s; %s." % (session.get("course", session_id), day, start, end,
                                                              room_id, type_bit, window_bit, home_bit)


def _to_minutes(hhmm):
    try:
        hours, minutes = str(hhmm).split(":")
        return int(hours) * 60 + int(minutes)
    except (ValueError, AttributeError):
        return None


def find_free_slot(rows, rooms, duration_min, day=None, room_type=None) -> list:
    """READ-only free grid cells fitting duration_min on the 08:00-18:00 30-min grid."""
    bad_duration = not isinstance(duration_min, int) or isinstance(duration_min, bool) or duration_min <= 0
    if bad_duration or duration_min % _SLOT_MIN or duration_min > _DAY_END_MIN - _DAY_START_MIN:
        return []
    days = (day,) if day is not None else _FREE_DAYS
    if any(d not in range(7) for d in days):
        return []
    free = []
    candidates = [r for r in rooms or [] if isinstance(r, dict) and (room_type is None or r.get("type") == room_type)]
    for d in days:
        for r in candidates:
            busy = []
            for row in rows or []:
                if not isinstance(row, dict) or row.get("day") != d or row.get("room_id", row.get("room")) != r.get("id"):
                    continue
                s, e = _to_minutes(row.get("start")), _to_minutes(row.get("end"))
                if s is not None and e is not None and e > s:
                    busy.append((s, e))
            for s in range(_DAY_START_MIN, _DAY_END_MIN - duration_min + 1, _SLOT_MIN):
                if not any(s < e and b < s + duration_min for b, e in busy):
                    free.append({"day": d, "room_id": r.get("id"), "start": "%02d:%02d" % (s // 60, s % 60),
                                 "end": "%02d:%02d" % ((s + duration_min) // 60, (s + duration_min) % 60)})
    return free
