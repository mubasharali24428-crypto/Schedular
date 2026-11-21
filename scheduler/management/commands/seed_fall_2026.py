"""Seed the Fall 2026 MOCK dataset (dated recurrence) — idempotent, re-runnable.

    python manage.py seed_fall_2026                    # main demo dataset
    python manage.py seed_fall_2026 --dataset conflict # deliberately broken mini-term
    python manage.py seed_fall_2026 --reset            # remove exactly the fixture rows first

MOCK ONLY. The command refuses to run with DEBUG off (a production database)
unless `--allow-production` is passed explicitly — demo data never leaks into a
real deployment by accident, the same posture as every other seed in this repo.

Row ownership: everything here is keyed by the stable codes in
`scheduler/fall2026_fixture.py` (room-*, class-*/lab-*, meet-*, event-*,
user-*/instructor-*). `--reset` deletes exactly those codes and nothing else;
rooms are deleted only when no recurring meeting still references them, so
resetting one dataset never rips the floor out from under the other.

Login passwords: set `SCHED_FIXTURE_PASSWORD` to give the five fixture accounts a
useable password; unset (the default) leaves them unable to log in, which is the
right default for a shared machine.
"""
from __future__ import annotations

import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count

from scheduler import fall2026_fixture as fx
from scheduler.models import Room, Session, Student, StudentEnrollment
from scheduler.models_recurrence import (
    MeetingException,
    RecurringMeeting,
    Term,
    TermEvent,
)
from scheduler.models_section import Section
from scheduler.models_version import AppUser

DATASETS = ("main", "conflict")


class Command(BaseCommand):
    help = "Load the Fall 2026 MOCK dataset (terms, meetings, sessions, users). MOCK ONLY."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", choices=DATASETS, default="main")
        parser.add_argument("--reset", action="store_true",
                            help="delete exactly this dataset's fixture rows first")
        parser.add_argument("--allow-production", action="store_true",
                            help="allow seeding a DB with DEBUG off (default: refuse)")

    @transaction.atomic
    def handle(self, *args, **opts):
        from django.conf import settings
        if not settings.DEBUG and not opts["allow_production"]:
            raise CommandError(
                "refusing: DEBUG is off, this looks like a production database "
                "(re-run with --allow-production to override; MOCK data will be written)"
            )
        dataset = opts["dataset"]
        counts = {}
        if opts["reset"]:
            counts.update(self._reset(dataset))

        self._ensure_rooms()
        if dataset == "main":
            counts.update(self._seed_main())
        else:
            counts.update(self._seed_conflict())
        self.stdout.write(self.style.SUCCESS(
            f"MOCK dataset '{dataset}' seeded: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items()))
        ))

    # --- writers -------------------------------------------------------------

    def _ensure_rooms(self):
        for spec in fx.ROOMS:
            Room.objects.update_or_create(
                code=spec["code"],
                defaults={
                    "name": spec["name"],
                    "type": spec["room_type"],
                    "capacity": spec["capacity"],
                    "home_dept": spec["home_dept"],
                    "features": list(spec["features"]),
                },
            )

    def _ensure_users(self):
        """Auth users + AppUser profiles (both datasets share them)."""
        User = get_user_model()
        password = os.environ.get("SCHED_FIXTURE_PASSWORD", "")
        if not password:
            self.stdout.write("note: SCHED_FIXTURE_PASSWORD unset — fixture logins stay unusable")
        for spec in fx.AUTH_USERS:
            user, created = User.objects.get_or_create(
                username=spec["username"],
                defaults={"email": ""},
            )
            changed = False
            if spec["admin"] and (not user.is_superuser or not user.is_staff):
                user.is_superuser = user.is_staff = True
                changed = True
            if created or password:
                if password:
                    user.set_password(password)
                else:
                    user.set_unusable_password()
                changed = True
            if changed:
                user.save()
        for spec in fx.APP_USERS:
            user = User.objects.filter(username=spec["username"]).first() if spec["username"] else None
            match = {"erp_id": spec["erp_id"]} if spec["erp_id"] else {"user": user, "name": spec["name"]}
            AppUser.objects.update_or_create(
                **match,
                defaults={"name": spec["name"], "role": spec["role"],
                          "user": user, "department": spec["department"],
                          "erp_id": spec["erp_id"]},
            )

    def _seed_main(self):
        counts = {"main_terms": 0, "main_sessions": 0, "main_meetings": 0, "main_exceptions": 0,
                  "main_events": 0, "main_sections": 0, "main_students": 0, "main_enrollments": 0,
                  "users": 0}
        term, _ = Term.objects.update_or_create(
            code=fx.MAIN_TERM["code"],
            defaults={
                "name": fx.MAIN_TERM["name"],
                "start_date": fx.MAIN_TERM["start_date"],
                "end_date": fx.MAIN_TERM["end_date"],
                "timezone": fx.MAIN_TERM["timezone"],
                "notes": "MOCK dataset — seed_fall_2026. Demo data only.",
            },
        )
        counts["main_terms"] = 1
        for spec in fx.MAIN_SESSIONS:
            Section.objects.update_or_create(
                code=spec["section"],
                defaults={"semester": "2026-FALL", "department": spec["dept"]},
            )
            session, _ = Session.objects.update_or_create(
                code=spec["code"],
                defaults={
                    "course": spec["course"],
                    "duration_min": spec["duration_min"],
                    "section_ids": [spec["section"]],
                    "combined_strength": spec["strength"],
                    "required_room_type": spec["room_type"],
                    "teacher": spec["teacher"],
                    "dept": spec["dept"],
                },
            )
            counts["main_sessions"] += 1
        counts["main_sections"] = Section.objects.filter(
            code__in=sorted({s["section"] for s in fx.MAIN_SESSIONS})).count()
        self._ensure_users()
        counts["users"] = len(fx.AUTH_USERS)
        for spec in fx.STUDENTS:
            student, _ = Student.objects.update_or_create(
                erp_id=spec["erp_id"],
                defaults={
                    "roll_number": spec["roll_number"], "name": spec["name"],
                    "email": spec["email"], "department": spec["department"],
                    "semester": spec["semester"], "year": spec["year"],
                    "program": spec["program"], "section_ids": list(spec["section_ids"]),
                    "is_active": True,
                },
            )
            counts["main_students"] += 1
            for enroll_student, section_code, session_code in fx.ENROLLMENTS:
                if enroll_student != spec["erp_id"]:
                    continue
                StudentEnrollment.objects.get_or_create(
                    student=student,
                    section=Section.objects.get(code=section_code),
                    session=Session.objects.get(code=session_code),
                    defaults={"is_active": True},
                )
                counts["main_enrollments"] += 1
        for spec in fx.MAIN_MEETINGS:
            RecurringMeeting.objects.update_or_create(
                code=spec["code"],
                defaults={
                    "term": term,
                    "session": Session.objects.get(code=spec["session"]),
                    "room": Room.objects.get(code=spec["room"]),
                    "days": list(spec["days"]),
                    "start": spec["start"], "end": spec["end"],
                    "start_date": fx.MAIN_TERM["start_date"], "end_date": None,
                    "timezone": fx.MAIN_TERM["timezone"], "notes": "",
                },
            )
            counts["main_meetings"] += 1
        for spec in fx.MAIN_EXCEPTIONS:
            MeetingException.objects.update_or_create(
                meeting=RecurringMeeting.objects.get(code=spec["meeting"]),
                date=spec["date"],
                defaults={
                    "kind": spec["kind"],
                    "new_room": Room.objects.get(code=spec["new_room"]) if spec.get("new_room") else None,
                    "reason": spec["reason"],
                },
            )
            counts["main_exceptions"] += 1
        for spec in fx.MAIN_EVENTS:
            TermEvent.objects.update_or_create(
                code=spec["code"],
                defaults={
                    "term": term, "title": spec["title"], "kind": spec["kind"],
                    "start_date": spec["start_date"], "end_date": spec["end_date"],
                    "all_day": spec["all_day"], "start": spec["start"], "end": spec["end"],
                    "room": None, "location": spec["location"], "reason": spec["reason"],
                },
            )
            counts["main_events"] += 1
        return counts

    def _seed_conflict(self):
        counts = {"conflict_terms": 0, "conflict_sessions": 0, "conflict_meetings": 0,
                  "conflict_enrollments": 0}
        term, _ = Term.objects.update_or_create(
            code=fx.CONFLICT_TERM["code"],
            defaults={
                "name": fx.CONFLICT_TERM["name"],
                "start_date": fx.CONFLICT_TERM["start_date"],
                "end_date": fx.CONFLICT_TERM["end_date"],
                "timezone": fx.CONFLICT_TERM["timezone"],
                "notes": "MOCK dataset — deliberately broken (conflict demo).",
            },
        )
        counts["conflict_terms"] = 1
        for spec in fx.CONFLICT_SESSIONS:
            Section.objects.update_or_create(
                code=spec["section"],
                defaults={"semester": "2026-FALL", "department": spec["dept"]},
            )
            Session.objects.update_or_create(
                code=spec["code"],
                defaults={
                    "course": spec["course"], "duration_min": spec["duration_min"],
                    "section_ids": [spec["section"]], "combined_strength": spec["strength"],
                    "required_room_type": spec["room_type"], "teacher": spec["teacher"],
                    "dept": spec["dept"],
                },
            )
            counts["conflict_sessions"] += 1
        self._ensure_users()
        for spec in fx.CONFLICT_MEETINGS:
            RecurringMeeting.objects.update_or_create(
                code=spec["code"],
                defaults={
                    "term": term, "session": Session.objects.get(code=spec["session"]),
                    "room": Room.objects.get(code=spec["room"]), "days": list(spec["days"]),
                    "start": spec["start"], "end": spec["end"],
                    "start_date": spec["start_date"], "end_date": spec["end_date"],
                    "timezone": fx.CONFLICT_TERM["timezone"], "notes": "",
                },
            )
            counts["conflict_meetings"] += 1
        student = Student.objects.filter(erp_id="ERP-2026-1001").first()
        if student is not None:
            for row in fx.CONFLICT_ENROLLMENTS:
                if row["student"] != student.erp_id:
                    continue
                StudentEnrollment.objects.get_or_create(
                    student=student,
                    section=Section.objects.get(code=row["section"]),
                    session=Session.objects.get(code=row["session"]),
                    defaults={"is_active": True},
                )
                counts["conflict_enrollments"] += 1
        return counts

    # --- reset (exact fixture-owned codes only) --------------------------------

    def _reset(self, dataset: str) -> dict:
        """Delete exactly the chosen dataset's rows and report per-model counts.

        Counts are taken with .count() BEFORE each delete: Django's delete()
        return value includes cascaded rows, which would report "15 terms" for
        one term. Rooms are inventory shared with the other dataset: a room is
        deleted only when no recurring meeting still references it.
        """
        counts = {}
        if dataset == "main":
            term_code = fx.MAIN_TERM["code"]
            counts["reset_events"] = TermEvent.objects.filter(term__code=term_code).count()
            counts["reset_exceptions"] = MeetingException.objects.filter(
                meeting__term__code=term_code).count()
            counts["reset_meetings"] = RecurringMeeting.objects.filter(term__code=term_code).count()
            counts["reset_terms"] = Term.objects.filter(code=term_code).count()
            counts["reset_enrollments"] = StudentEnrollment.objects.filter(
                session__code__in=fx.MAIN_SESSION_CODES).count()
            counts["reset_sessions"] = Session.objects.filter(code__in=fx.MAIN_SESSION_CODES).count()
            counts["reset_sections"] = Section.objects.filter(
                code__in=sorted({s["section"] for s in fx.MAIN_SESSIONS})).count()
            counts["reset_students"] = Student.objects.filter(
                erp_id__in=[s["erp_id"] for s in fx.STUDENTS]).count()
            User = get_user_model()
            counts["reset_users"] = User.objects.filter(username__in=fx.AUTH_USERNAMES).count()
            counts["reset_appusers"] = AppUser.objects.filter(
                erp_id__in=[u["erp_id"] for u in fx.APP_USERS if u["erp_id"]]).count()
            unreferenced = Room.objects.filter(code__in=fx.ROOM_CODES).annotate(
                n=Count("recurring_meetings")).filter(n=0)
            counts["reset_rooms"] = unreferenced.count()

            Term.objects.filter(code=term_code).delete()          # meetings/events/exceptions cascade
            Session.objects.filter(code__in=fx.MAIN_SESSION_CODES).delete()  # enrollments cascade
            Student.objects.filter(erp_id__in=[s["erp_id"] for s in fx.STUDENTS]).delete()
            Section.objects.filter(code__in=sorted({s["section"] for s in fx.MAIN_SESSIONS})).delete()
            User.objects.filter(username__in=fx.AUTH_USERNAMES).delete()  # AppUser cascades via user FK
            AppUser.objects.filter(
                erp_id__in=[u["erp_id"] for u in fx.APP_USERS if u["erp_id"]]).delete()
            for room in Room.objects.filter(code__in=fx.ROOM_CODES).annotate(
                    n=Count("recurring_meetings")).filter(n=0):
                room.delete()
        else:
            term_code = fx.CONFLICT_TERM["code"]
            counts["reset_meetings"] = RecurringMeeting.objects.filter(term__code=term_code).count()
            counts["reset_terms"] = Term.objects.filter(code=term_code).count()
            counts["reset_enrollments"] = StudentEnrollment.objects.filter(
                session__code__in=fx.CONFLICT_SESSION_CODES).count()
            counts["reset_sessions"] = Session.objects.filter(
                code__in=fx.CONFLICT_SESSION_CODES).count()
            counts["reset_sections"] = Section.objects.filter(
                code__in=sorted({s["section"] for s in fx.CONFLICT_SESSIONS})).count()

            Term.objects.filter(code=term_code).delete()
            Session.objects.filter(code__in=fx.CONFLICT_SESSION_CODES).delete()
            Section.objects.filter(
                code__in=sorted({s["section"] for s in fx.CONFLICT_SESSIONS})).delete()
        counts = {k: v for k, v in counts.items() if v}
        return counts
