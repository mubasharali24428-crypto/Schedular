"""Dated recurrence engine — pure functions over plain dicts, no Django imports.

The database half is `scheduler/models_recurrence.py`; this module is the math:
expand weekly patterns into dated occurrences (timezone-correct), apply
cancelled/moved exceptions and term closures, then scan for room / instructor /
student conflicts and capacity warnings. Everything takes and returns plain
dicts so it is testable without a database, in the same style as `solver/`.

Shapes (all ids are stable fixture/user strings, never pk):

meeting    {id, session_id, room_id|None, days:[0-6...], start:"HH:MM",
            end:"HH:MM", start_date, end_date|None, timezone}
exception  {meeting_id, date, kind:"cancelled"|"moved", new_date|None,
            new_day|None, new_start, new_end, new_room_id|None, reason}
term       {name, start_date, end_date, timezone}
closure    {start_date, end_date, title}          (inclusive date range)
occurrence {meeting_id, session_id, room_id, date, weekday, start, end,
            status:"scheduled"|"cancelled"|"moved", original_date|None,
            reason, timezone, start_dt, end_dt}   (dt = tz-aware datetimes)

Time handling: occurrences are wall-clock ("09:00" is 09:00 on every date,
before and after a DST change); every date step is `timedelta(days=...)` on
`date` objects, never 24-hour arithmetic on datetimes, so a DST transition
cannot shift, drop or duplicate an occurrence. `end <= start` on the wall
clock means the occurrence crosses midnight and ends on the following date.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, time as dt_time
from zoneinfo import ZoneInfo

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

OCCURRENCE_STATUSES = ("scheduled", "cancelled", "moved")


# --- parsing / validation ----------------------------------------------------

def parse_date(value, field: str = "date") -> date:
    """ISO date or datetime.date -> date; anything else is rejected loudly."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise ValueError(f"{field}: not an ISO date: {value!r}") from exc
    raise ValueError(f"{field}: expected YYYY-MM-DD, got {value!r}")


def parse_time(value, field: str = "time") -> dt_time:
    """'HH:MM' (24h) -> time; rejects 9:00, 24:00, 9:60 and friends."""
    if isinstance(value, dt_time):
        return value
    if isinstance(value, str):
        text = value.strip()
        if len(text) == 5 and text[2] == ":" and text[:2].isdigit() and text[3:].isdigit():
            hours, minutes = int(text[:2]), int(text[3:])
            if 0 <= hours <= 23 and 0 <= minutes <= 59:
                return dt_time(hours, minutes)
        raise ValueError(f"{field}: expected HH:MM (24h), got {value!r}")
    raise ValueError(f"{field}: expected HH:MM (24h), got {value!r}")


def _zone(name: str) -> ZoneInfo:
    if not name or not isinstance(name, str):
        raise ValueError(f"timezone: expected an IANA name, got {name!r}")
    try:
        return ZoneInfo(name)
    except Exception as exc:
        raise ValueError(f"timezone: unknown IANA zone {name!r}") from exc


def _validate_days(days) -> list:
    if not isinstance(days, (list, tuple)) or not days:
        raise ValueError("days: a weekly meeting needs at least one weekday")
    out = []
    for day in days:
        if not isinstance(day, int) or isinstance(day, bool) or not 0 <= day <= 6:
            raise ValueError(f"days: {day!r} is not a weekday 0-6")
        if day in out:
            raise ValueError(f"days: duplicate weekday {day}")
        out.append(day)
    return out


# --- expansion ---------------------------------------------------------------

def weekly_dates(start: date, end: date, days) -> list:
    """Every date in [start, end] whose weekday is in `days`, ascending."""
    wanted = set(_validate_days(days))
    if end < start:
        return []
    out = []
    cursor = start
    step = timedelta(days=1)  # date arithmetic: DST-proof by construction
    while cursor <= end:
        if cursor.weekday() in wanted:
            out.append(cursor)
        cursor += step
    return out


def _interval(day: date, start: str, end: str, tz: ZoneInfo) -> tuple:
    """Wall-clock start/end for one occurrence -> (start_dt, end_dt).

    `end <= start` crosses midnight: the end lands on the next date. The wall
    time is combined with the zone per-date, so the UTC instants differ across
    a DST change while the wall clock stays put.
    """
    start_t = parse_time(start, "start")
    end_t = parse_time(end, "end")
    if start_t == end_t:
        raise ValueError("start and end are identical: zero-length occurrence")
    start_dt = datetime.combine(day, start_t, tzinfo=tz)
    end_day = day + timedelta(days=1) if end_t <= start_t else day
    end_dt = datetime.combine(end_day, end_t, tzinfo=tz)
    return start_dt, end_dt


def _moved_date(original: date, exception: dict) -> date:
    """Date a moved occurrence lands on: new_date, else same-week new_day."""
    new_date = exception.get("new_date")
    new_day = exception.get("new_day")
    if new_date is not None:
        moved = parse_date(new_date, "new_date")
        if new_day is not None and moved.weekday() != new_day:
            raise ValueError(
                f"exception {exception.get('meeting_id')} {exception.get('date')}: "
                f"new_day {new_day} disagrees with new_date {moved}"
            )
        return moved
    if new_day is not None:
        if not isinstance(new_day, int) or isinstance(new_day, bool) or not 0 <= new_day <= 6:
            raise ValueError(f"new_day: {new_day!r} is not a weekday 0-6")
        monday = original - timedelta(days=original.weekday())
        return monday + timedelta(days=new_day)
    return original


def expand_meeting(meeting: dict, exceptions=(), closures=(), term: dict | None = None) -> list:
    """Expand one weekly meeting into dated occurrences, ascending.

    `term` is required when the meeting has no `end_date` (open-ended): the
    term's `end_date` is the horizon. The meeting's range is clipped to the
    term on both ends. Closures remove occurrences; the two exception kinds
    mark them:
    * cancelled -> kept in the output with status "cancelled" (a UI wants to
      show it struck through) but excluded from conflict/capacity scanning;
    * moved -> emitted once at its new slot with status "moved" and
      `original_date` set; parser rules for new_date/new_day/new_start/
      new_end/new_room_id.
    """
    if not isinstance(meeting, dict):
        raise ValueError("meeting: expected a dict")
    meeting_id = meeting.get("id")
    if not meeting_id:
        raise ValueError("meeting: missing id")
    days = _validate_days(meeting.get("days"))
    start_date = parse_date(meeting.get("start_date"), "start_date")
    end_raw = meeting.get("end_date")
    if end_raw is None:
        if term is None:
            raise ValueError(f"meeting {meeting_id}: open-ended (no end_date) needs a term horizon")
        end_date = parse_date(term.get("end_date"), "term.end_date")
    else:
        end_date = parse_date(end_raw, "end_date")
    if end_date < start_date:
        raise ValueError(f"meeting {meeting_id}: end_date {end_date} precedes start_date {start_date}")

    tz_name = meeting.get("timezone") or (term or {}).get("timezone") or "America/Los_Angeles"
    tz = _zone(tz_name)

    if term is not None:
        term_start = parse_date(term.get("start_date"), "term.start_date")
        term_end = parse_date(term.get("end_date"), "term.end_date")
        start_date = max(start_date, term_start)
        end_date = min(end_date, term_end)

    # Parsed up-front so an invalid rule is rejected even on an empty range.
    _interval(start_date, meeting.get("start"), meeting.get("end"), tz)

    by_date: dict = {}
    for exc in exceptions or ():
        if exc.get("meeting_id") != meeting_id:
            continue
        target = parse_date(exc.get("date"), "exception.date")
        if exc.get("kind") not in ("cancelled", "moved"):
            raise ValueError(f"exception on {target}: unknown kind {exc.get('kind')!r}")
        if target in by_date:
            raise ValueError(f"exception: two rows for meeting {meeting_id} on {target}")
        by_date[target] = exc

    closure_ranges = []
    for closure in closures or ():
        closure_ranges.append((
            parse_date(closure.get("start_date"), "closure.start_date"),
            parse_date(closure.get("end_date"), "closure.end_date"),
        ))

    occurrences = []
    for day in weekly_dates(start_date, end_date, days):
        if any(c_start <= day <= c_end for c_start, c_end in closure_ranges):
            continue
        exc = by_date.get(day)
        if exc is not None and exc.get("kind") == "cancelled":
            start_dt, end_dt = _interval(day, meeting.get("start"), meeting.get("end"), tz)
            occurrences.append({
                "meeting_id": meeting_id,
                "session_id": meeting.get("session_id"),
                "room_id": meeting.get("room_id"),
                "date": day.isoformat(),
                "weekday": day.weekday(),
                "start": meeting.get("start"),
                "end": meeting.get("end"),
                "status": "cancelled",
                "original_date": None,
                "reason": (exc.get("reason") or "").strip(),
                "timezone": tz_name,
                "start_dt": start_dt,
                "end_dt": end_dt,
            })
            continue

        if exc is not None:  # moved
            moved_day = _moved_date(day, exc)
            if term is not None:
                term_start = parse_date(term.get("start_date"), "term.start_date")
                term_end = parse_date(term.get("end_date"), "term.end_date")
                if not term_start <= moved_day <= term_end:
                    raise ValueError(
                        f"exception on {day}: moved date {moved_day} falls outside the term"
                    )
            new_start = (exc.get("new_start") or "").strip() or meeting.get("start")
            new_end = (exc.get("new_end") or "").strip() or meeting.get("end")
            new_room = exc.get("new_room_id") or meeting.get("room_id")
            start_dt, end_dt = _interval(moved_day, new_start, new_end, tz)
            occurrences.append({
                "meeting_id": meeting_id,
                "session_id": meeting.get("session_id"),
                "room_id": new_room,
                "date": moved_day.isoformat(),
                "weekday": moved_day.weekday(),
                "start": new_start,
                "end": new_end,
                "status": "moved",
                "original_date": day.isoformat(),
                "reason": (exc.get("reason") or "").strip(),
                "timezone": tz_name,
                "start_dt": start_dt,
                "end_dt": end_dt,
            })
            continue

        start_dt, end_dt = _interval(day, meeting.get("start"), meeting.get("end"), tz)
        occurrences.append({
            "meeting_id": meeting_id,
            "session_id": meeting.get("session_id"),
            "room_id": meeting.get("room_id"),
            "date": day.isoformat(),
            "weekday": day.weekday(),
            "start": meeting.get("start"),
            "end": meeting.get("end"),
            "status": "scheduled",
            "original_date": None,
            "reason": "",
            "timezone": tz_name,
            "start_dt": start_dt,
            "end_dt": end_dt,
        })

    occurrences.sort(key=lambda o: (o["date"], o["start"], o["meeting_id"]))
    return occurrences


def expand_all(meetings, exceptions=(), closures=(), term: dict | None = None) -> list:
    """Every meeting expanded; output sorted by (date, start, meeting_id)."""
    out = []
    for meeting in meetings:
        out.extend(expand_meeting(meeting, exceptions, closures, term))
    out.sort(key=lambda o: (o["date"], o["start"], o["meeting_id"]))
    return out


# --- conflict + capacity scanning -------------------------------------------

def _overlap(a: dict, b: dict) -> bool:
    """Strict interval overlap; back-to-back is not a conflict."""
    return a["start_dt"] < b["end_dt"] and b["start_dt"] < a["end_dt"]


def _pair(a: dict, b: dict, detail: str) -> dict:
    return {
        "date": a["date"],
        "a_meeting": a["meeting_id"],
        "b_meeting": b["meeting_id"],
        "a_session": a["session_id"],
        "b_session": b["session_id"],
        "a_room": a["room_id"],
        "b_room": b["room_id"],
        "a_start": a["start"],
        "a_end": a["end"],
        "b_start": b["start"],
        "b_end": b["end"],
        "detail": detail,
    }


def find_conflicts(occurrences, *, sessions, enrollments=None) -> dict:
    """Scan expanded occurrences for room / instructor / student conflicts.

    * room: same room, overlapping interval, same date. Missing rooms are
      skipped (reported by `capacity_warnings` instead).
    * instructor: same teacher (Session.teacher), overlapping, different
      rooms or not — a teacher cannot be in two places at once.
    * student: one student enrolled (active enrollment) in two different
      sessions whose occurrences overlap. `enrollments` maps
      student_id -> [session_id, ...].

    Cancelled occurrences are excluded everywhere. Output lists are sorted
    deterministically and each entry names both sides.
    """
    sessions = sessions or {}
    enrollments = enrollments or {}
    live = [o for o in occurrences if o.get("status") != "cancelled"]

    room_conflicts, instructor_conflicts = [], []
    by_room: dict = {}
    by_teacher: dict = {}
    for occ in live:
        if occ.get("room_id"):
            by_room.setdefault(occ["room_id"], []).append(occ)
        teacher = (sessions.get(occ.get("session_id")) or {}).get("teacher") or ""
        if teacher:
            by_teacher.setdefault(teacher, []).append(occ)

    for room_id in sorted(by_room):
        group = sorted(by_room[room_id], key=lambda o: (o["date"], o["start"], o["meeting_id"]))
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a["date"] == b["date"] and _overlap(a, b):
                    room_conflicts.append(_pair(a, b, f"room {room_id}"))

    for teacher in sorted(by_teacher):
        group = sorted(by_teacher[teacher], key=lambda o: (o["date"], o["start"], o["meeting_id"]))
        for i, a in enumerate(group):
            for b in group[i + 1:]:
                if a["date"] == b["date"] and _overlap(a, b):
                    instructor_conflicts.append(_pair(a, b, f"instructor {teacher}"))

    student_conflicts = []
    for student_id in sorted(enrollments):
        session_ids = list(dict.fromkeys(enrollments[student_id]))
        if len(session_ids) < 2:
            continue
        by_session: dict = {}
        for occ in live:
            if occ.get("session_id") in session_ids:
                by_session.setdefault(occ["session_id"], []).append(occ)
        for i, session_a in enumerate(session_ids):
            for session_b in session_ids[i + 1:]:
                for a in by_session.get(session_a, ()):
                    for b in by_session.get(session_b, ()):
                        if a["date"] == b["date"] and _overlap(a, b):
                            student_conflicts.append(
                                _pair(a, b, f"student {student_id}")
                            )

    student_conflicts.sort(
        key=lambda p: (p["date"], p["a_start"], p["a_meeting"], p["b_meeting"], p["detail"])
    )
    return {
        "room": room_conflicts,
        "instructor": instructor_conflicts,
        "student": student_conflicts,
    }


def capacity_warnings(occurrences, *, sessions, rooms) -> list:
    """Per-occurrence capacity overflow + missing-room/missing-instructor rows.

    * "capacity" — session demand (combined_strength == enrolled) exceeds the
      occurrence room's capacity. keyed per (session, room) so a 13-week
      overflow reports once, not once per week.
    * "unassigned_room" — a live occurrence with no room: not a conflict, but
      not schedulable either.
    * "missing_instructor" — session has no teacher; once per session.
    """
    sessions = sessions or {}
    rooms = rooms or {}
    warnings, seen = [], set()
    for occ in occurrences:
        if occ.get("status") == "cancelled":
            continue
        session_id = occ.get("session_id")
        info = sessions.get(session_id) or {}
        strength = info.get("strength") or 0
        room_id = occ.get("room_id")
        if not room_id:
            key = ("unassigned_room", session_id, occ["date"], occ["meeting_id"])
            if key not in seen:
                seen.add(key)
                warnings.append({
                    "kind": "unassigned_room", "session_id": session_id,
                    "date": occ["date"], "meeting_id": occ["meeting_id"],
                    "detail": "no room assigned",
                })
            continue
        room = rooms.get(room_id) or {}
        capacity = room.get("capacity") or 0
        if capacity and strength > capacity:
            key = ("capacity", session_id, room_id)
            if key not in seen:
                seen.add(key)
                warnings.append({
                    "kind": "capacity", "session_id": session_id, "room_id": room_id,
                    "strength": strength, "capacity": capacity, "date": occ["date"],
                    "meeting_id": occ["meeting_id"],
                    "detail": f"{strength} enrolled > {capacity} seats",
                })
    for session_id in sorted(sessions):
        info = sessions[session_id]
        if not (info.get("teacher") or "").strip():
            warnings.append({
                "kind": "missing_instructor", "session_id": session_id,
                "detail": "no instructor assigned",
            })
    warnings.sort(key=lambda w: (w["kind"], w["session_id"], w.get("date") or ""))
    return warnings


def build_report(term: dict, meetings, exceptions=(), closures=(), *,
                 sessions, rooms=None, enrollments=None) -> dict:
    """One call producing everything a term page or a test reads."""
    occurrences = expand_all(meetings, exceptions, closures, term)
    conflicts = find_conflicts(occurrences, sessions=sessions, enrollments=enrollments)
    warnings = capacity_warnings(occurrences, sessions=sessions, rooms=rooms or {})
    counts = {
        "meetings": len(list(meetings)),
        "occurrences": len(occurrences),
        "cancelled": sum(1 for o in occurrences if o["status"] == "cancelled"),
        "moved": sum(1 for o in occurrences if o["status"] == "moved"),
        "room_conflicts": len(conflicts["room"]),
        "instructor_conflicts": len(conflicts["instructor"]),
        "student_conflicts": len(conflicts["student"]),
        "warnings": len(warnings),
    }
    return {
        "term": term,
        "occurrences": occurrences,
        "conflicts": conflicts,
        "warnings": warnings,
        "counts": counts,
    }
