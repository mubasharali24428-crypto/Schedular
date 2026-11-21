"""A2 solver — pure dict contracts. No Django, no ORM, no I/O (AGENTS.md ownership).

Frozen shapes (do not drift without an A0 stamp):
    Session       {id, course, duration_min 60-180, is_merged False, section_ids[],
                   combined_strength}
    Room          {id, erp_id nullable, capacity, type theory|lab, home_dept,
                   windows[{days, start, end, applies_to}]}
    ChangeRequest {id, teacher, proposed_day, proposed_start, proposed_duration,
                   proposed_room, reason, status}
    Solver.solve(request: dict) -> {assignments[], conflicts[], score}

A2 S1 = shapes + signature only. Hard placement lands S2+.
"""

from __future__ import annotations

import re
from typing import Any

MIN_DURATION_MIN = 60
MAX_DURATION_MIN = 180
SLOT_MIN = 30
ROOM_TYPES = ("theory", "lab")
CHANGE_REQUEST_STATUSES = ("pending", "approved", "rejected")
# Merge capacity rule: combined_strength + 10% buffer must fit the room.
# Integer percent is authoritative: float 0.10 rounds 100 up to 111 (ceil), which
# would wrongly reject an exactly-sized room.
CAPACITY_BUFFER = 0.10
CAPACITY_BUFFER_PERCENT = 10

_REQUEST_KEYS = ("sessions", "rooms", "change_requests", "warm_starts", "fixed_assignments")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class ContractError(ValueError):
    """A payload does not match a frozen shape. Drift stops the line."""

    def __init__(self, what: str, problems: list[str]) -> None:
        self.what = what
        self.problems = problems
        super().__init__(f"{what}: " + "; ".join(problems))


def _fail(what: str, problems: list[str]) -> None:
    if problems:
        raise ContractError(what, problems)


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int) else None


def _time(value: Any) -> bool:
    return isinstance(value, str) and bool(_TIME_RE.match(value))


def _minutes(hhmm: str) -> int:
    hh, mm = hhmm.split(":")
    return int(hh) * 60 + int(mm)


def _string_list(raw, what: str, problems: list) -> list:
    """A list of non-empty strings (equipment tags, feature codes); absent => []."""
    value = raw if raw is not None else []
    if not isinstance(value, (list, tuple)):
        problems.append(f"{what} must be a list")
        return []
    cleaned: list = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            problems.append(f"{what} entries must be non-empty strings")
            return []
        cleaned.append(item)
    return cleaned


def _window_minutes(value) -> int | None:
    """A window bound as HH:MM or minutes-since-midnight (idempotent: the
    normalized session carries minutes, and it must survive a re-normalize)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= 24 * 60 else None
    return _minutes(value) if _time(value) else None


def _slot_windows(raw, what: str, problems: list) -> list:
    """Availability windows (3.9): [{day 0-6, start, end}]; absent => []."""
    value = raw if raw is not None else []
    if not isinstance(value, (list, tuple)):
        problems.append(f"{what} must be a list")
        return []
    cleaned: list = []
    for window in value:
        if not isinstance(window, dict):
            problems.append(f"each {what} entry must be a dict")
            return []
        day = _as_int(window.get("day"))
        start = _window_minutes(window.get("start"))
        end = _window_minutes(window.get("end"))
        if day is None or not 0 <= day <= 6 or start is None or end is None:
            problems.append(f"{what} entry needs day 0-6 and HH:MM start/end, got {window!r}")
            return []
        if start >= end:
            problems.append(f"{what} entry start must be before end")
            return []
        cleaned.append({"day": day, "start": start, "end": end})
    return cleaned


def normalize_window(raw: dict) -> dict:
    """Validate one room window. `days` accepts 0=Mon..6=Sun ints or day names."""
    problems: list[str] = []
    days = raw.get("days")
    normalized: list[int] = []
    if not isinstance(days, (list, tuple)) or not days:
        problems.append("days must be a non-empty list")
    else:
        for day in days:
            if isinstance(day, str) and day[:3].lower() in _DAY_NAMES:
                normalized.append(_DAY_NAMES.index(day[:3].lower()))
            elif (index := _as_int(day)) is not None and 0 <= index <= 6:
                normalized.append(index)
            else:
                problems.append(f"day {day!r} is not 0-6 or mon-sun")
    start, end = raw.get("start"), raw.get("end")
    if not _time(start):
        problems.append(f"start {start!r} is not HH:MM")
    if not _time(end):
        problems.append(f"end {end!r} is not HH:MM")
    if _time(start) and _time(end) and _minutes(start) >= _minutes(end):
        problems.append("start must be before end")
    applies_to = raw.get("applies_to")
    if not isinstance(applies_to, str) or not applies_to.strip():
        problems.append("applies_to must be a non-empty label")
    _fail("Window", problems)
    return {"days": normalized, "start": start, "end": end, "applies_to": applies_to}


def normalize_room(raw: dict) -> dict:
    """Room shape; windows default to empty — never prefilled here (MOCK lives in seeds)."""
    problems: list[str] = []
    if not raw.get("id"):
        problems.append("id is required")
    room_type = raw.get("type")
    if room_type not in ROOM_TYPES:
        problems.append(f"type {room_type!r} must be one of {ROOM_TYPES}")
    capacity = _as_int(raw.get("capacity"))
    if capacity is None or capacity <= 0:
        problems.append("capacity must be a positive int")
    windows = raw.get("windows", [])
    if not isinstance(windows, (list, tuple)):
        problems.append("windows must be a list")
    features = _string_list(raw.get("features"), "features", problems)
    _fail("Room", problems)
    return {
        "id": raw["id"],
        "erp_id": raw.get("erp_id"),  # nullable on purpose
        "capacity": capacity,
        "type": room_type,
        "home_dept": raw.get("home_dept"),
        # P3 (3.7): equipment tags the feature match reads. Absent => [].
        "features": features,
        "windows": [normalize_window(w) for w in windows],
    }


def normalize_session(raw: dict) -> dict:
    """Session shape; is_merged defaults OFF, section_ids defaults empty."""
    problems: list[str] = []
    session_id = raw.get("id")
    if not isinstance(session_id, str) or not session_id.strip():
        problems.append("id is required and must be a non-empty string")
    if not raw.get("course"):
        problems.append("course is required")
    duration = _as_int(raw.get("duration_min"))
    if duration is None or not MIN_DURATION_MIN <= duration <= MAX_DURATION_MIN:
        problems.append(f"duration_min must be {MIN_DURATION_MIN}-{MAX_DURATION_MIN}")
    is_merged = raw.get("is_merged", False)
    if not isinstance(is_merged, bool):
        problems.append("is_merged must be a bool")
    section_ids = raw.get("section_ids", [])
    if not isinstance(section_ids, (list, tuple)):
        problems.append("section_ids must be a list")
    strength = _as_int(raw.get("combined_strength"))
    if strength is None or strength < 0:
        problems.append("combined_strength must be a non-negative int")
    required_room_type = raw.get("required_room_type")
    if required_room_type is not None and required_room_type not in ROOM_TYPES:
        problems.append(f"required_room_type {required_room_type!r} must be one of {ROOM_TYPES} or null")
    parts = _normalize_parts(raw.get("parts"), duration, problems)
    if is_merged and parts:
        problems.append("a merged session cannot be split (merge is opt-in and atomic)")
    required_features = _string_list(raw.get("required_features"), "required_features", problems)
    prefer = _slot_windows(raw.get("prefer"), "prefer", problems)
    avoid = _slot_windows(raw.get("avoid"), "avoid", problems)
    _fail("Session", problems)
    return {
        "id": raw["id"],
        "course": raw["course"],
        "duration_min": duration,
        "is_merged": is_merged,
        "section_ids": list(section_ids),
        "combined_strength": strength,
        # A2 S2 additive-optional proposal (needs an A0 stamp): without a teacher the
        # teacher-overlap rule cannot fire. Absent => no teacher constraint.
        "teacher_id": raw.get("teacher_id"),
        # A2 S3 additive-optional proposal: required room type. Absent => any room type.
        "required_room_type": required_room_type,
        # A2 S4 additive-optional proposal: which Room.windows group this session
        # belongs to ("freshers"). Absent => any group's window may host it.
        "windows_group": raw.get("windows_group"),
        # A2 S5 additive-optional proposal: owning department, driving the soft
        # home-room preference. Absent => no home preference applied.
        "dept": raw.get("dept"),
        # P3 (3.7): equipment the room must have (hard match). Absent => [].
        "required_features": required_features,
        # P3 (3.9): the owning teacher's preferred/avoided windows (soft). Absent => [].
        "prefer": prefer,
        "avoid": avoid,
        # A2 S6 additive-optional proposal: Admin/HOD split spec; solver only places it.
        "parts": parts,
    }


def _normalize_parts(raw_parts: Any, duration_min: int | None, problems: list) -> list | None:
    """Split spec (A2 S6): Admin/HOD decide the split, the solver only places it.

    `parts` is optional; when present it needs >= 2 entries summing to duration_min,
    each with `duration_min` and an optional fixed `day`.
    """
    if raw_parts is None:
        return None
    if not isinstance(raw_parts, (list, tuple)) or len(raw_parts) < 2:
        problems.append("parts must be a list of 2 or more blocks")
        return None
    parts: list = []
    total = 0
    for part in raw_parts:
        if not isinstance(part, dict):
            problems.append("each part must be a dict")
            continue
        part_duration = _as_int(part.get("duration_min"))
        if part_duration is None or part_duration < SLOT_MIN or part_duration > MAX_DURATION_MIN:
            problems.append(f"part duration_min must be {SLOT_MIN}-{MAX_DURATION_MIN}")
            continue
        day = part.get("day")
        if day is not None and (_as_int(day) is None or not 0 <= day <= 6):
            problems.append(f"part day {day!r} is not 0-6 or null")
            continue
        total += part_duration
        parts.append({"duration_min": part_duration, "day": day})
    if parts and duration_min is not None and total != duration_min:
        problems.append(f"parts sum to {total}, session duration_min is {duration_min}")
    return parts


def normalize_change_request(raw: dict) -> dict:
    """Teacher request shape; optional fields stay optional, status defaults to pending."""
    problems: list[str] = []
    if not raw.get("id"):
        problems.append("id is required")
    if not raw.get("teacher"):
        problems.append("teacher is required")
    if not raw.get("reason"):
        problems.append("reason is required")
    status = raw.get("status", "pending")
    if status not in CHANGE_REQUEST_STATUSES:
        problems.append(f"status {status!r} must be one of {CHANGE_REQUEST_STATUSES}")
    proposed_day = raw.get("proposed_day")
    if proposed_day is not None and (_as_int(proposed_day) is None or not 0 <= proposed_day <= 6):
        problems.append(f"proposed_day {proposed_day!r} is not 0-6 or null")
    proposed_start = raw.get("proposed_start")
    if proposed_start is not None and not _time(proposed_start):
        problems.append(f"proposed_start {proposed_start!r} is not HH:MM or null")
    proposed_duration = raw.get("proposed_duration")
    if proposed_duration is not None:
        proposed_duration = _as_int(proposed_duration)
        if proposed_duration is None or not SLOT_MIN <= proposed_duration <= MAX_DURATION_MIN:
            problems.append(f"proposed_duration must be {SLOT_MIN}-{MAX_DURATION_MIN} or null")
    proposed_room = raw.get("proposed_room")
    if proposed_room is not None and not isinstance(proposed_room, str):
        problems.append("proposed_room must be a room id or null")
    allow_day_move = raw.get("allow_day_move", False)
    if not isinstance(allow_day_move, bool):
        problems.append("allow_day_move must be a bool")
    _fail("ChangeRequest", problems)
    return {
        "id": raw["id"],
        "teacher": raw["teacher"],
        "proposed_day": proposed_day,
        "proposed_start": proposed_start,
        "proposed_duration": proposed_duration,
        "proposed_room": proposed_room,
        "reason": raw["reason"],
        "status": status,
        # A2 S8 additive-optional proposal: an explicit day move is the only way the
        # same-day-only rule is waived (domain rule: never a day move unless asked).
        "allow_day_move": allow_day_move,
    }


def normalize_request(raw: dict) -> dict:
    """Whole solver payload: {sessions[], rooms[], change_requests[]} (last two optional)."""
    if not isinstance(raw, dict):
        raise ContractError("SolverRequest", ["payload must be a dict"])
    sessions = raw.get("sessions")
    # P24: empty sessions allowed (a department scope may own zero sessions);
    # non-empty behavior is unchanged.
    if not isinstance(sessions, (list, tuple)):
        raise ContractError("SolverRequest", ["sessions must be a list"])
    rooms = raw.get("rooms", [])
    changes = raw.get("change_requests", [])
    warm_starts = raw.get("warm_starts", [])
    fixed = raw.get("fixed_assignments", [])
    problems: list[str] = []
    if not isinstance(rooms, (list, tuple)):
        problems.append("rooms must be a list")
    if not isinstance(changes, (list, tuple)):
        problems.append("change_requests must be a list")
    if not isinstance(warm_starts, (list, tuple)):
        problems.append("warm_starts must be a list")
    if not isinstance(fixed, (list, tuple)):
        problems.append("fixed_assignments must be a list")
    _fail("SolverRequest", problems)
    normalized_fixed = []
    room_ids = {room.get("id") for room in rooms}
    for row in fixed:
        if not isinstance(row, dict):
            problems.append("each fixed assignment must be a dict")
            continue
        day = _as_int(row.get("day"))
        start, end = _window_minutes(row.get("start")), _window_minutes(row.get("end"))
        sections = _string_list(row.get("section_ids"), "fixed section_ids", problems)
        teacher = row.get("teacher_id")
        if (day is None or not 0 <= day <= 6 or start is None or end is None
                or not 8 * 60 <= start < end <= 18 * 60 or start % SLOT_MIN or end % SLOT_MIN
                or row.get("room_id") not in room_ids
                or (teacher is not None and not isinstance(teacher, str))):
            problems.append(f"invalid fixed assignment {row!r}")
            continue
        normalized_fixed.append({"day": day, "start": start, "end": end,
                                 "room_id": row["room_id"], "teacher_id": teacher,
                                 "section_ids": sections})
    _fail("SolverRequest", problems)
    return {
        "sessions": [normalize_session(s) for s in sessions],
        "rooms": [normalize_room(r) for r in rooms],
        "change_requests": [normalize_change_request(c) for c in changes],
        "warm_starts": warm_starts,
        "fixed_assignments": normalized_fixed,
    }


def resources(session: dict, room_id: str) -> list:
    """Calendar resources one block consumes: its room, teacher and sections.

    Single source of truth — the placement engine (solver.py) and the scorer
    (score.py) must never disagree about what counts as a clash.
    """
    keys = [("room", room_id)]
    if session.get("teacher_id"):
        keys.append(("teacher", session["teacher_id"]))
    keys.extend(("section", section) for section in session["section_ids"])
    return keys


def request_shape() -> dict:
    """Keys the solver accepts — used by tests and by A5's contract harness."""
    return {"required": ("sessions",), "optional": _REQUEST_KEYS[1:]}
