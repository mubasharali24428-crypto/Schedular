"""A4 S5 — assistant tool specs. Tools propose and read; the solver decides.

Project decision (2026-09-29): the LLM never writes the timetable. That is enforced
here structurally rather than by asking the model nicely: every spec carries
`writes_timetable: False`, there is no apply/publish/save tool to call, and
`validate_tool_call` rejects anything the spec does not define.

Conflict codes are deliberately *not* enumerated here — they arrive as data in the
solver result, so A4 cannot drift out of sync with the lane that mints them.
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
