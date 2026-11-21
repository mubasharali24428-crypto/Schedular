"""One assembly of a student's published timetable, shared by the API and the UI (R3.1, F-22).

`Assignment.session_id` / `room_id` hold `Session.code` / `Room.code` strings frozen at publish
time, not foreign keys, so rows are resolved by code. The old views called
`select_related('session', 'room')` on those string columns and filtered them with Session
primary keys, which raised FieldError for any student whose term had a published version.
"""
from __future__ import annotations

from scheduler.models import Room, Session
from scheduler.reschedule_api import published_version

DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def student_timetable_data(student):
    """`(version, courses, timetable)`; `version` is None when the term has nothing published."""
    version = published_version(student.semester, student.department)
    if version is None:
        return None, [], []
    sessions = {
        s.code: s for s in Session.objects.filter(
            enrollments__student=student, enrollments__is_active=True).distinct()}
    assignments = list(version.assignments.filter(session_id__in=sessions))
    rooms = {r.code: r for r in Room.objects.filter(code__in={a.room_id for a in assignments})}
    courses, timetable = [], []
    for a in sorted(assignments, key=lambda a: (a.day, a.start, a.session_id)):
        session, room = sessions[a.session_id], rooms.get(a.room_id)
        courses.append({
            "session_id": session.id, "session_code": session.code, "course": session.course,
            "teacher": a.substitute_teacher or session.teacher, "duration_min": session.duration_min, "day": a.day,
            "start": a.start, "end": a.end, "room": a.room_id,
            "room_type": room.type if room else None, "part_index": a.part_index,
        })
        timetable.append({
            "session_code": session.code,
            "day": a.day, "day_name": DAY_NAMES[a.day], "start": a.start, "end": a.end,
            "course": session.course, "teacher": a.substitute_teacher or session.teacher, "room": a.room_id or "TBD",
            "room_type": room.type if room else "theory",
        })
    return version, courses, timetable
