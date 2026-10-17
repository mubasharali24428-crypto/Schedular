"""Occurrence feeds: pure CSV/ICS shaping (no Django, no DB)."""
from export.occurrences import build_ics, to_csv

OCCURRENCES = [
    {"meeting_id": "m1", "session_id": "CS-101", "room_id": "room-a", "date": "2026-09-02",
     "weekday": 2, "start": "09:00", "end": "10:00", "status": "scheduled"},
    {"meeting_id": "m1", "session_id": "CS-101", "room_id": "room-a", "date": "2026-10-12",
     "weekday": 0, "start": "23:30", "end": "00:30", "status": "moved"},
    {"meeting_id": "m2", "session_id": "PH-200", "room_id": None, "date": "2026-09-03",
     "weekday": 3, "start": "11:00", "end": "12:00", "status": "cancelled"},
]
COURSE_OF = {"CS-101": "Intro, Programming", "PH-200": "Physics"}
TEACHER_OF = {"CS-101": "Lee, J", "PH-200": "Ng"}
ROOM_LABEL = {"room-a": "Science 101"}


def test_csv_header_and_rows():
    body = to_csv(OCCURRENCES, course_of=COURSE_OF, teacher_of=TEACHER_OF, room_label=ROOM_LABEL)
    lines = body.splitlines()
    assert lines[0] == "date,weekday,start,end,course,teacher,room,status"
    assert len(lines) == 4
    assert lines[1] == '2026-09-02,Wed,09:00,10:00,"Intro, Programming","Lee, J",Science 101,scheduled'
    assert lines[3].endswith(",cancelled")


def test_csv_falls_back_to_codes_for_unknown_labels():
    body = to_csv(OCCURRENCES[2:], course_of={}, teacher_of={}, room_label={})
    assert body.splitlines()[1] == "2026-09-03,Thu,11:00,12:00,PH-200,,,cancelled"


def test_ics_one_vevent_per_occurrence_with_unique_uids():
    ics = build_ics(OCCURRENCES, term_code="fall-2026", term_name="Fall 2026",
                    course_of=COURSE_OF, teacher_of=TEACHER_OF, room_label=ROOM_LABEL)
    assert ics.count("BEGIN:VEVENT") == 3 and ics.count("END:VEVENT") == 3
    assert "UID:occurrence-fall-2026-m1-2026-09-02@scheduler.local" in ics
    assert "UID:occurrence-fall-2026-m1-2026-10-12@scheduler.local" in ics
    assert "X-WR-CALNAME:Term Fall 2026" in ics
    assert ics.startswith("BEGIN:VCALENDAR") and ics.endswith("END:VCALENDAR\r\n")


def test_ics_midnight_crossing_ends_next_day():
    ics = build_ics(OCCURRENCES[1:2], term_code="t", term_name="T")
    assert "DTSTART:20261012T233000" in ics
    assert "DTEND:20261013T003000" in ics


def test_ics_cancelled_status_and_no_location_without_room():
    ics = build_ics(OCCURRENCES[2:], term_code="t", term_name="T")
    assert "STATUS:CANCELLED" in ics
    assert "LOCATION:" not in ics


def test_ics_escapes_teacher_commas():
    ics = build_ics(OCCURRENCES[:1], term_code="t", term_name="T", teacher_of=TEACHER_OF)
    assert "DESCRIPTION:Lee\\, J" in ics
