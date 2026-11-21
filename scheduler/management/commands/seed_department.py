"""A0 unblock — load the CSE department dataset into the database.

    python manage.py seed_department
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from scheduler.models import ChangeRequest, Room, Session
from scheduler.models_section import Section
from scheduler.models_windows import RoomWindow
from scheduler.dept_seed import (
    SEMESTER, sessions_from_courses, change_requests_for_dept, teacher_department_map
)
from scheduler.dept_seed_more import DATASETS
from scheduler.seed import repair_teacher_row, seed_teacher_row


class Command(BaseCommand):
    help = "Load a MOCK department dataset (rooms, windows, sessions, sections, teachers, requests)."

    def add_arguments(self, parser):
        parser.add_argument("--allow-production", action="store_true",
                            help="allow seeding a DB with DEBUG off (default: refuse)")
        parser.add_argument("--dept", default="CSE", choices=[*DATASETS, "all"],
                            help="CSE (default), ECE, MECH or all three")

    @transaction.atomic
    def handle(self, *args, **options):
        from django.conf import settings
        from django.db import connection
        from scheduler.management.commands._seed_guard import require_seedable

        require_seedable("seed_department", debug=settings.DEBUG,
                         db_name=connection.settings_dict.get("NAME"),
                         allow_production=options.get("allow_production", False))
        counts = {"rooms": 0, "windows": 0, "sessions": 0, "sections": 0, "teachers": 0,
                  "teachers_dept_repaired": 0, "teachers_linked": 0, "requests": 0}
        chosen = list(DATASETS) if options["dept"] == "all" else [options["dept"]]
        for name in chosen:
            self._load(DATASETS[name], counts)
        summary = ", ".join(
            f"{key}+{count}" for key, count in counts.items() if count or not key.startswith("teachers_"))
        self.stdout.write(self.style.SUCCESS(
            f"{'+'.join(chosen)} department seed complete ({summary} created; existing rows left alone)"))

    def _load(self, ds, counts):
        # Rooms + windows
        for payload in ds["rooms"]:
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

        # Sessions (from dept_seed courses)
        for payload in sessions_from_courses(ds["courses"], ds["prefix"]):
            # Two silent mismatches, both of which leave a NULL behind instead of
            # raising:
            #   * sessions_from_courses() names the owning teacher `teacher_id`
            #     (the fixtures' key); the column is `teacher`. Reading
            #     payload.get("teacher") misses, and re-seeding then writes NULL
            #     over a good value -- data loss, not a no-op.
            #   * the payloads carry no `dept` key at all; this dataset is one
            #     department, so the owning department is the module constant.
            #     A NULL `dept` silently disables the home-room weighting.
            teacher = payload.get("teacher_id")
            dept = payload.get("dept") or ds["department"]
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
                    "dept": dept,
                },
            )
            counts["sessions"] += created
            if not created:
                # get_or_create leaves an existing row's nulls alone, so re-apply
                # the payload's proposal fields when they differ -- that is what
                # repairs a row written before `dept`/`teacher` were populated.
                # Both belong in this tuple: the migration only backfills rows
                # present at migrate time, and this is the only path that
                # reaches an existing row.
                optional = {
                    "teacher": teacher,
                    "required_room_type": payload.get("required_room_type"),
                    "windows_group": payload.get("windows_group"),
                    "dept": dept,
                }
                changed = [
                    field for field, value in optional.items()
                    if getattr(session, field) != value
                ]
                for field in changed:
                    setattr(session, field, optional[field])
                if changed:
                    session.save(update_fields=changed)

        # Sections
        for code, department in ds["sections"]:
            _, created = Section.objects.get_or_create(
                code=code, defaults={"semester": SEMESTER, "department": department}
            )
            counts["sections"] += created

        # Teachers. The department comes from this module's own dataset
        # (COURSES -> SECTIONS), never from a literal: `t-joshi` teaches nothing
        # in COURSES, so it resolves to "" and is denied, which is the correct
        # outcome for an undeterminable teacher.
        for name in ds["teachers"]:
            department = teacher_department_map([name], ds["courses"], ds["sections"])[name]
            _, created = seed_teacher_row(name, department)
            counts["teachers"] += created
            if not created:
                # get_or_create never touches an existing row, so this repair
                # branch is what fixes a deployed DB's teachers -- both the
                # empty `department` that hides them from every non-admin and
                # the missing `user` link that makes a logged-in teacher resolve
                # to department="" no matter what the seed says.
                fixed_dept, linked = repair_teacher_row(name, department)
                counts["teachers_dept_repaired"] += int(fixed_dept)
                counts["teachers_linked"] += int(linked)

        # Change requests (sample data names CSE teachers)
        for payload in change_requests_for_dept() if ds["department"] == "CSE" else []:
            _, created = ChangeRequest.objects.get_or_create(
                teacher=payload["teacher"], proposed_day=payload["proposed_day"], defaults=payload
            )
            counts["requests"] += created
