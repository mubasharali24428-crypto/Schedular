"""A6 — plan the exam week from the session registry (dry-run by default).

One exam per session (students = combined_strength, sections = the session's
sections, invigilators = the session's teacher), rooms = every non-meeting
room, existing non-cancelled ExamSitting rows reserved first. Prints the
plan; --confirm writes each placement through services.create_exam_sitting
so every existing validation gate (lock, clash, capacity, blackout) holds.
"""
from django.core.management.base import BaseCommand, CommandError

from scheduler.models import Room, Session
from scheduler.models_surface import ExamSitting


class Command(BaseCommand):
    help = ("Plan the exam week with solver.exams: one exam per session, "
            "deterministic greedy with spread scoring. Dry-run by default; "
            "--confirm writes ExamSitting rows through the validated service.")

    def add_arguments(self, parser):
        parser.add_argument("--department", default="", help="restrict to one department")
        parser.add_argument("--course", action="append", default=[],
                            help="restrict to these course codes (repeatable)")
        parser.add_argument("--confirm", action="store_true",
                            help="write planned sittings (dry-run without it)")

    def handle(self, *args, **opts):
        from solver.exams import plan_exams as solve_exams

        sessions = Session.objects.all()
        if opts["department"]:
            sessions = sessions.filter(dept=opts["department"])
        if opts["course"]:
            sessions = sessions.filter(course__in=opts["course"])
        sessions = sessions.order_by("code")
        if not sessions.exists():
            raise CommandError("no sessions match — nothing to plan")

        exams = [{
            "id": session.code, "course": session.course,
            "students": session.combined_strength or 0,
            "duration_min": max(60, min(180, session.duration_min)),
            "section_ids": list(session.section_ids or []),
            "required_room_type": session.required_room_type,
            "invigilators": [session.teacher] if session.teacher else [],
        } for session in sessions]
        rooms = [{"id": room.code, "capacity": room.capacity, "type": room.type,
                  "home_dept": room.home_dept,
                  "windows": [w.to_contract() for w in room.window_rows.all()]}
                 for room in Room.objects.exclude(type="meeting")]
        existing = [{
            "exam_id": sitting.code,
            "day": sitting.day,
            "start": int(sitting.start[:2]) * 60 + int(sitting.start[3:]),
            "end": int(sitting.end[:2]) * 60 + int(sitting.end[3:]),
            "room_id": sitting.room.code,
            "section_ids": list(sitting.session.section_ids or []) if sitting.session else [],
            "invigilator": sitting.invigilator or "",
        } for sitting in ExamSitting.objects.exclude(status="cancelled").select_related("session", "room")]

        result = solve_exams({"exams": exams, "rooms": rooms,
                              "existing_sittings": existing})
        for placement in result["placements"]:
            invigilators = ", ".join(placement["invigilators"]) or "—"
            self.stdout.write(
                f"{placement['exam_id']}: day {placement['day']} "
                f"{placement['start']}-{placement['end']} in {placement['room_id']} "
                f"(invigilator: {invigilators})")
        for conflict in result["conflicts"]:
            self.stdout.write(self.style.WARNING(
                f"{conflict['exam_id']}: {conflict['code']} — {conflict['detail']}"))
        self.stdout.write(f"score {result['score']} (same-cohort-day cost; 0 is fully spread)")

        if not opts["confirm"]:
            self.stdout.write(self.style.SUCCESS("dry-run — re-run with --confirm to write the planned sittings"))
            return
        if result["conflicts"]:
            raise CommandError("plan has unresolved conflicts — resolve them before --confirm")

        from scheduler import services
        written, failed = 0, []
        for placement in result["placements"]:
            try:
                services.create_exam_sitting(
                    None, code=placement["exam_id"],
                    title=next(s.course for s in sessions if s.code == placement["exam_id"]),
                    session_code=placement["exam_id"], day=placement["day"],
                    start=placement["start"], end=placement["end"],
                    room_code=placement["room_id"],
                    invigilator=placement["invigilators"][0] if placement["invigilators"] else "")
                written += 1
            except Exception as exc:  # noqa: BLE001 — report every refusal, keep going
                failed.append(f"{placement['exam_id']}: {exc}")
        for line in failed:
            self.stdout.write(self.style.WARNING(f"not written: {line}"))
        self.stdout.write(self.style.SUCCESS(f"wrote {written} sitting(s), {len(failed)} refused"))
