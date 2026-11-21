"""A5 occurrence feeds — dated term exports (CSV + ICS) for the /schedule/ page.

Pure functions of their arguments (no Django import, no I/O): the view reads
the DB through `scheduler.recurrence` and hands plain occurrence dicts here.
An occurrence's shape is `scheduler.recurrence`'s:
{meeting_id, session_id, room_id, date(ISO), weekday(int), start/end(HH:MM),
status in {scheduled, cancelled, moved}}.
"""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta

from export.formats import _escape_ics  # shared RFC 5545 TEXT escape (same lane)

_DAY_NAME = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

CSV_HEADER = ["date", "weekday", "start", "end", "course", "teacher", "room", "status"]


def _labels(occurrence, course_of, teacher_of, room_label):
    course = course_of.get(occurrence["session_id"], occurrence["session_id"])
    teacher = teacher_of.get(occurrence["session_id"], "")
    room = room_label.get(occurrence["room_id"] or "", occurrence["room_id"] or "")
    return course, teacher, room


def to_csv(occurrences, *, course_of=None, teacher_of=None, room_label=None) -> str:
    """One row per dated occurrence, report order preserved."""
    course_of, teacher_of, room_label = course_of or {}, teacher_of or {}, room_label or {}
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(CSV_HEADER)
    for occ in occurrences:
        course, teacher, room = _labels(occ, course_of, teacher_of, room_label)
        weekday = _DAY_NAME[occ["weekday"]] if 0 <= occ["weekday"] <= 6 else "?"
        writer.writerow([occ["date"], weekday, occ["start"], occ["end"],
                         course, teacher, room, occ["status"]])
    return out.getvalue()


def _stamp(day: date, hhmm: str) -> str:
    hours, minutes = hhmm.split(":")
    return f"{day:%Y%m%d}T{int(hours):02d}{int(minutes):02d}00"


def build_ics(occurrences, *, term_code: str, term_name: str,
              course_of=None, teacher_of=None, room_label=None) -> str:
    """RFC 5545 VCALENDAR: one dated VEVENT per occurrence — no RRULE, the
    dates are already expanded (unlike formats.build_ics's weekly series).
    `end <= start` on the wall clock means the occurrence crosses midnight
    and ends on the following date (mirrors scheduler.recurrence's rule)."""
    course_of, teacher_of, room_label = course_of or {}, teacher_of or {}, room_label or {}
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//scheduler//term occurrences//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:" + _escape_ics(f"Term {term_name}"),
    ]
    for occ in occurrences:
        day = date.fromisoformat(occ["date"])
        end_day = day + timedelta(days=1) if occ["end"] <= occ["start"] else day
        course, teacher, room = _labels(occ, course_of, teacher_of, room_label)
        event = [
            "BEGIN:VEVENT",
            f"UID:occurrence-{_escape_ics(term_code)}-{_escape_ics(str(occ['meeting_id']))}-"
            f"{occ['date']}@scheduler.local",
            "DTSTAMP:" + _stamp(day, occ["start"]),
            f"SUMMARY:{_escape_ics(str(course))}",
            "DTSTART:" + _stamp(day, occ["start"]),
            "DTEND:" + _stamp(end_day, occ["end"]),
        ]
        if room:
            event.append(f"LOCATION:{_escape_ics(str(room))}")
        if teacher:
            event.append(f"DESCRIPTION:{_escape_ics(str(teacher))}")
        if occ["status"] == "cancelled":
            event.append("STATUS:CANCELLED")
        event.append("END:VEVENT")
        lines += event
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
