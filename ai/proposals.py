"""A4 S7 — propose a move: same-day first, and never a silent day move.

Domain rule (AGENTS.md): a seminar/exception change is a same-day room swap; a day
move happens only when one is explicitly wanted. So the assistant searches the
session's own day first and, when that day has no room, *says so* instead of
quietly moving the class to another day — the silent version is precisely the
change the teacher did not ask for.

The result is a proposal, never an edit: this module returns a ChangeRequest-shaped
dict (frozen keys only) plus its own flags, and it never writes to the timetable.

`allow_day_move` is deliberately *not* placed inside the ChangeRequest: it is an
A2-proposed field that A0 has not stamped, so A4 reports needing approval in its
own return value instead of propagating an unapproved contract change.
"""

from __future__ import annotations

from copy import deepcopy

SLOT_MIN = 30
DAY_START_MIN = 8 * 60
DAY_END_MIN = 18 * 60
DAYS = (0, 1, 2, 3, 4)
CHANGE_REQUEST_KEYS = ("id", "teacher", "proposed_day", "proposed_start", "proposed_duration", "proposed_room", "reason", "status")

# This module checks clashes against the result it was given; it is not a second
# constraint engine. Room windows and room type are the solver's pre-check.
UNVERIFIED_NOTE = "slot is a candidate: the solver's clash pre-check must confirm it before anything is written"


def _minutes(hhmm: str) -> int:
    hour, minute = hhmm.split(":")
    return int(hour) * 60 + int(minute)


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _overlaps(a_start, a_end, b_start, b_end) -> bool:
    return a_start < b_end and b_start < a_end


def _session_index(request: dict) -> dict:
    return {session["id"]: session for session in request.get("sessions", [])}


def _teacher_placement(request: dict, result: dict, teacher: str = None,
                       session_id: str = None):
    """(placement, session) for one session's placement, or (None, reason).

    ``session_id`` targets an exact session (assistant UI); otherwise the
    teacher's first placement is used (the original behavior).
    """
    index = _session_index(request)
    if session_id is not None:
        session = index.get(session_id)
        if session is None:
            return None, f"unknown session {session_id!r}"
        for assignment in result["assignments"]:
            if assignment["session_id"] == session_id:
                return assignment, session
        return None, f"session {session_id!r} has no published placement"
    if not any(session.get("teacher_id") for session in index.values()):
        return None, "the session payload carries no teacher_id, so I cannot tell which classes are this teacher's"
    for assignment in result["assignments"]:
        session = index.get(assignment["session_id"], {})
        if session.get("teacher_id") == teacher:
            return assignment, session
    return None, f"no placed class for teacher {teacher!r}"


def _free(result: dict, request: dict, session: dict, moving: dict, day: int, start: int, end: int, room_id: str) -> bool:
    index = _session_index(request)
    for assignment in result["assignments"]:
        if assignment is moving:
            continue
        if assignment["day"] != day:
            continue
        other_start, other_end = _minutes(assignment["start"]), _minutes(assignment["end"])
        if not _overlaps(start, end, other_start, other_end):
            continue
        other = index.get(assignment["session_id"], {})
        same_room = assignment["room_id"] == room_id
        same_teacher = session.get("teacher_id") and other.get("teacher_id") == session.get("teacher_id")
        same_section = set(session.get("section_ids", [])) & set(other.get("section_ids", []))
        if same_room or same_teacher or same_section:
            return False
    return True


def _slots(duration: int) -> list:
    return [start for start in range(DAY_START_MIN, DAY_END_MIN - duration + 1, SLOT_MIN)]


DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _group_of(window: dict) -> str:
    """Mirror of solver.windows.group_of, kept local (no cross-lane import):
    strip any MOCK: marker so a 'freshers' session matches a 'MOCK:freshers' window."""
    label = str(window.get("applies_to", "")).strip()
    if label.lower().startswith("mock:"):
        label = label[len("mock:"):]
    return label.strip().lower()


def _fits_room(session: dict, room: dict, day: int, start: int, end: int) -> bool:
    """Candidate filter in front of the solver's own re-check: never propose a slot
    the room cannot host (wrong type, wrong windows group, or outside its
    MOCK-labelled window)."""
    required = session.get("required_room_type")
    if required and room.get("type") and room["type"] != required:
        return False
    group = session.get("windows_group")
    windows = room.get("windows") or []
    if not windows:
        return True
    for window in windows:
        if group is not None and _group_of(window) != str(group).strip().lower():
            continue
        days = [DAY_NAMES.index(value[:3].lower()) if isinstance(value, str) else value for value in window["days"]]
        if day in days and _minutes(window["start"]) <= start and end <= _minutes(window["end"]):
            return True
    return False


def _candidates(request, result, session, moving, day, preferred_room: str | None) -> list:
    rooms = [room for room in request.get("rooms", [])]
    if preferred_room:
        rooms = [room for room in rooms if room["id"] == preferred_room] + [room for room in rooms if room["id"] != preferred_room]
    found = []
    for start in _slots(session["duration_min"]):
        end = start + session["duration_min"]
        for room in rooms:
            room_id = room["id"]
            if not _fits_room(session, room, day, start, end):
                continue
            if day == moving["day"] and start == _minutes(moving["start"]) and room_id == moving["room_id"]:
                continue  # the slot it already occupies is not a proposal
            if not _free(result, request, session, moving, day, start, end, room_id):
                continue
            found.append(
                {
                    "day": day,
                    "start": _hhmm(start),
                    "end": _hhmm(end),
                    "room_id": room_id,
                    "same_day": day == moving["day"],
                    "room_changed": room_id != moving["room_id"],
                }
            )
    return found


def _change_request(teacher: str, option: dict, duration: int, reason: str) -> dict:
    return {
        "id": f"prop-{teacher}-{option['day']}-{option['start'].replace(':', '')}-{option['room_id']}",
        "teacher": teacher,
        "proposed_day": option["day"],
        "proposed_start": option["start"],
        "proposed_duration": duration,
        "proposed_room": option["room_id"],
        "reason": reason,
        "status": "pending",
    }


def propose_move(request: dict, result: dict, teacher: str = None, allow_day_move: bool = False,
                 reason: str = "teacher requested a change", preferred_room: str | None = None,
                 session_id: str = None) -> dict:
    """{ok, same_day, requires_explicit_approval, change_request, alternatives, notes}.

    Pass ``session_id`` to target one exact session (assistant UI); otherwise the
    teacher's first placement is used, which is the original contract.
    """
    deepcopy(result)  # proves this module never edits the timetable it reads
    moving, session = _teacher_placement(request, result, teacher, session_id=session_id)
    if moving is None:
        return {"ok": False, "same_day": None, "requires_explicit_approval": False, "change_request": None,
                "alternatives": [], "notes": [session]}

    owner = teacher or session.get("teacher_id") or ""
    same_day_options = _candidates(request, result, session, moving, moving["day"], preferred_room)
    if same_day_options:
        option = same_day_options[0]
        return {
            "ok": True,
            "same_day": True,
            "requires_explicit_approval": False,
            "change_request": _change_request(owner, option, session["duration_min"], reason),
            "alternatives": same_day_options[1:4],
            "notes": ["same-day slot available; no day move needed", UNVERIFIED_NOTE],
        }

    other_day_options = []
    if allow_day_move:
        for day in [d for d in DAYS if d != moving["day"]]:
            other_day_options.extend(_candidates(request, result, session, moving, day, preferred_room))
    if other_day_options:
        option = other_day_options[0]
        return {
            "ok": True,
            "same_day": False,
            "requires_explicit_approval": True,
            "change_request": _change_request(owner, option, session["duration_min"], reason),
            "alternatives": other_day_options[1:4],
            "notes": ["no same-day slot; this proposal MOVES the class to another day and needs explicit approval", UNVERIFIED_NOTE],
        }
    note = (
        f"no free slot on day {moving['day']} for {owner}; ask the teacher before moving the day"
        if not allow_day_move
        else f"no free slot on any day this week for {owner}"
    )
    return {"ok": False, "same_day": None, "requires_explicit_approval": False, "change_request": None,
            "alternatives": [], "notes": [note]}
