"""A0 unblock — load A1's MOCK fixtures into the database (idempotent).

`scheduler/seed.py` held the MOCK dicts but nothing ever wrote them to a table, so
every grid rendered empty. This command is the missing writer; it is the only place
that turns the fixtures into rows, and it is safe to run repeatedly.

    python manage.py seed_mock
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from scheduler.models import ChangeRequest, Room, Session
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion
from scheduler.models_windows import RoomWindow
from scheduler.dept_seed import teacher_department_map
from scheduler.seed import (
    MOCK_MECH_ROOMS,
    MOCK_MECH_SESSIONS,
    MOCK_ROOMS,
    MOCK_SESSIONS,
    repair_teacher_row,
    seed_teacher_row,
)

SEMESTER = "2026-ODD"
SECTIONS = [
    ("A", "CSE"),
    ("B", "CSE"),
    ("CSE-A", "CSE"),
    ("MECH-C", "MECH"),
]
TEACHERS = ["t-rao", "t-iyer", "t-menon", "t-shah"]
# These four are the CSE roster's first four names, and COURSES in dept_seed is
# the only fixture data in this project that places any of them in a department
# (the MOCK payloads here belong to t-cse-1/t-cse-2/t-mech-1, different people).
# So the department is DERIVED from that dataset rather than hand-written here:
# one map, one derivation, no second copy to drift. A name the dataset cannot
# place resolves to "" and stays denied.
TEACHER_DEPARTMENTS = teacher_department_map(TEACHERS)
REQUESTS = [
    {"teacher": "t-rao", "proposed_day": 2, "proposed_start": "09:30", "proposed_duration": 90,
     "proposed_room": "R101", "reason": "department meeting on Monday", "status": "pending"},
    {"teacher": "t-iyer", "proposed_day": 1, "proposed_start": "11:00", "proposed_duration": 120,
     "proposed_room": "L201", "reason": "lab equipment shared with another section", "status": "pending"},
]


class Command(BaseCommand):
    help = "Load the MOCK fixtures (rooms, windows, sessions, sections, teachers, requests, versions)."

    def add_arguments(self, parser):
        parser.add_argument("--allow-production", action="store_true",
                            help="allow seeding a DB with DEBUG off (default: refuse)")

    @transaction.atomic
    def handle(self, *args, **options):
        from django.conf import settings
        from django.db import connection
        from scheduler.management.commands._seed_guard import require_seedable

        require_seedable("seed_mock", debug=settings.DEBUG,
                         db_name=connection.settings_dict.get("NAME"),
                         allow_production=options.get("allow_production", False))
        counts = {"rooms": 0, "windows": 0, "sessions": 0, "sections": 0, "teachers": 0,
                  "teachers_dept_repaired": 0, "teachers_linked": 0, "requests": 0, "versions": 0}

        for payload in MOCK_ROOMS + MOCK_MECH_ROOMS:
            room, created = Room.objects.get_or_create(
                code=payload["id"],
                defaults={
                    "erp_id": payload.get("erp_id"),
                    "capacity": payload["capacity"],
                    "type": payload["type"],
                    "home_dept": payload["home_dept"],
                },
            )
            counts["rooms"] += created
            for window in payload.get("windows", []):
                _, made = RoomWindow.objects.get_or_create(
                    room=room,
                    days=window["days"],
                    start=window["start"],
                    end=window["end"],
                    applies_to=window.get("applies_to", "MOCK:all"),
                )
                counts["windows"] += made

        for payload in MOCK_SESSIONS + MOCK_MECH_SESSIONS:
            # The fixtures name the owning teacher `teacher_id`; the column the
            # solver reads is `teacher`. Mapping it here is what makes the
            # teacher-overlap rule live on a fresh seed, exactly as persisting
            # `dept` is what makes the home-room weighting live.
            teacher = payload.get("teacher_id")
            session, created = Session.objects.get_or_create(
                code=payload["id"],
                defaults={
                    "course": payload["course"],
                    "duration_min": payload["duration_min"],
                    "is_merged": payload.get("is_merged", False),
                    "section_ids": payload["section_ids"],
                    "combined_strength": payload["combined_strength"],
                    "teacher": teacher,
                    "required_room_type": payload.get("required_room_type"),
                    "windows_group": payload.get("windows_group"),
                    "dept": payload.get("dept"),
                },
            )
            counts["sessions"] += created
            if not created:
                # Backfill rows created before the columns existed: get_or_create
                # leaves an existing row's nulls alone, so the seed re-applies the
                # payload's proposal fields when they are missing. Without `dept`
                # and `teacher` in this tuple a re-seed of a pre-fix database keeps
                # them NULL -- the migration only backfills rows present at
                # migrate time, and get_or_create never touches an existing row.
                optional = {
                    "teacher": teacher,
                    "required_room_type": payload.get("required_room_type"),
                    "windows_group": payload.get("windows_group"),
                    "dept": payload.get("dept"),
                }
                changed = [
                    field for field, value in optional.items()
                    if getattr(session, field) != value
                ]
                for field in changed:
                    setattr(session, field, optional[field])
                if changed:
                    session.save(update_fields=changed)

        for code, department in SECTIONS:
            _, created = Section.objects.get_or_create(
                code=code, defaults={"semester": SEMESTER, "department": department}
            )
            counts["sections"] += created

        for name in TEACHERS:
            department = TEACHER_DEPARTMENTS.get(name, "")
            _, created = seed_teacher_row(name, department)
            counts["teachers"] += created
            if not created:
                # get_or_create leaves an existing row alone, so a re-seed is the
                # ONLY path that reaches a row written before `department` and
                # `user` were populated -- and that row is exactly the one every
                # non-admin currently cannot see. Repair, then report it: a
                # silent repair is how this stayed invisible for five batches.
                fixed_dept, linked = repair_teacher_row(name, department)
                counts["teachers_dept_repaired"] += int(fixed_dept)
                counts["teachers_linked"] += int(linked)

        for payload in REQUESTS:
            _, created = ChangeRequest.objects.get_or_create(
                teacher=payload["teacher"], proposed_day=payload["proposed_day"], defaults=payload
            )
            counts["requests"] += created

        # P23 — one version per (semester, department). CSE keeps draft+published
        # (as before); MECH seeds draft ONLY — dual-published waits for P30's
        # picker scoping (global-latest pickers would silently serve the wrong
        # dept's snapshot). A0-ruled 2026-10-01, sessions affected: P23 only.
        for department in ("CSE", "MECH"):
            states = ("draft", "published") if department == "CSE" else ("draft",)
            for state in states:
                version, created = TimetableVersion.objects.get_or_create(
                    semester=SEMESTER, department=department, state=state
                )
            counts["versions"] += created
            if state == "published":
                # The demo published version must carry a real snapshot, like any
                # version published through the UI: solve once, store the rows.
                # solve_and_store only writes drafts (D2) — flip, solve, flip back.
                from scheduler.assignments_api import solve_and_store

                version.state = "draft"
                version.save(update_fields=["state"])
                placed, conflicts = solve_and_store(version)
                version.state = "published"
                version.save(update_fields=["state"])
                self._stored = (placed, conflicts)

        summary = ", ".join(
            f"{name}+{count}" for name, count in counts.items() if count or not name.startswith("teachers_"))
        stored = getattr(self, "_stored", None)
        if stored:
            summary += f"; published snapshot: {stored[0]} assignments, {stored[1]} conflicts"
        self.stdout.write(self.style.SUCCESS(f"MOCK seed complete ({summary} created; existing rows left alone)"))
