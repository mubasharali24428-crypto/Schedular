"""Dated student calendar combining published patterns and term exceptions."""
from datetime import timedelta

from django.db.models import Q

from scheduler.models import Room
from scheduler.models_recurrence import Term
from scheduler.models_surface import ExamSitting
from scheduler.recurrence import expand_meeting
from scheduler.student_timetable import DAY_NAMES, student_timetable_data


def student_calendar_rows(student, first_date, last_date):
    version, courses, weekly = student_timetable_data(student)
    if version is None:
        return []
    enrolled = {c["session_code"] for c in courses}
    term = Term.objects.filter(Q(code__iexact=student.semester) |
                               Q(name__iexact=student.semester)).first()
    meetings = list(term.meetings.filter(session__code__in=enrolled)
                    .select_related("session", "room")) if term else []
    overridden = {m.session.code for m in meetings}
    closures = [{"start_date": e.start_date, "end_date": e.end_date, "title": e.title}
                for e in term.events.filter(kind="closure")] if term else []
    rows = []
    cursor = first_date
    while cursor <= last_date:
        if (term is None or term.start_date <= cursor <= term.end_date) and not any(
                c["start_date"] <= cursor <= c["end_date"] for c in closures):
            rows.extend({**r, "date": cursor} for r in weekly
                        if r["day"] == cursor.weekday() and r["session_code"] not in overridden)
        cursor += timedelta(days=1)
    for meeting in meetings:
        exceptions = [{"meeting_id": meeting.code, "date": x.date, "kind": x.kind,
                       "new_date": x.new_date, "new_day": x.new_day,
                       "new_start": x.new_start, "new_end": x.new_end,
                       "new_room_id": x.new_room.code if x.new_room else None,
                       "reason": x.reason}
                      for x in meeting.exceptions.select_related("new_room")]
        for row in expand_meeting({
                "id": meeting.code, "session_id": meeting.session.code,
                "room_id": meeting.room.code if meeting.room else None,
                "days": meeting.days, "start": meeting.start, "end": meeting.end,
                "start_date": meeting.start_date, "end_date": meeting.end_date,
                "timezone": meeting.timezone}, exceptions, closures,
                term={"start_date": term.start_date, "end_date": term.end_date}):
            from datetime import date
            when = date.fromisoformat(row["date"])
            if first_date <= when <= last_date and row["status"] != "cancelled":
                rows.append({"date": when, "day": when.weekday(), "day_name": DAY_NAMES[when.weekday()],
                             "start": row["start"], "end": row["end"],
                             "room": row["room_id"] or "TBD", "course": meeting.session.course,
                             "teacher": meeting.session.teacher, "status": row["status"]})
    for exam in ExamSitting.objects.filter(session__code__in=enrolled).exclude(status="cancelled"):
        when = first_date + timedelta(days=(exam.day - first_date.weekday()) % 7)
        while when <= last_date:
            rows.append({"date": when, "day": exam.day, "day_name": DAY_NAMES[exam.day],
                         "start": exam.start, "end": exam.end, "room": exam.room.code,
                         "course": "Exam: " + exam.title, "teacher": exam.invigilator})
            when += timedelta(days=7)
    from scheduler.services import blackouts_for
    rooms = {r.code: r for r in Room.objects.all()}
    rows = [r for r in rows if not blackouts_for(rooms.get(r["room"]), r["date"])]
    return sorted(rows, key=lambda r: (r["date"], r["start"], r["course"]))
