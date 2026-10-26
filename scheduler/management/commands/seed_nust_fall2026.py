"""Seed the Fall 2026 realistic (NUST-shaped) MOCK dataset.

    python manage.py seed_nust_fall2026                  # write rooms/teachers/sections/sessions
    python manage.py seed_nust_fall2026 --export-csv     # also drop pilot-format CSVs in fixtures/
    python manage.py seed_nust_fall2026 --solve          # also create + solve a DRAFT version
    python manage.py seed_nust_fall2026 --reset          # delete exactly this fixture's rows first

MOCK ONLY: the command refuses to run with DEBUG off unless `--allow-production`
is passed, the same posture as every other seed in this repo, so demo data can
never leak into a real deployment by accident.

Row ownership for `--reset` is the fixture's own code prefixes (`scheduler/
nust_fall2026.py` is the single source): rooms CT**/CL**/ET**/EL**/HALL-*,
sessions CSE**/ECE**, sections C*s*/E*s*, teachers t-nu-*. Nothing else is touched,
so resetting this dataset never rips rows out from under another seed.
"""
from __future__ import annotations

import csv
import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from scheduler import nust_fall2026 as nx
from scheduler.models import Room, Session
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion
from scheduler.models_windows import RoomWindow
from scheduler.seed import repair_teacher_row, seed_teacher_row

CSV_DIR = "fixtures/nust_fall2026"
ROOM_PREFIXES = ("CT", "CL", "ET", "EL", "HALL-")


class Command(BaseCommand):
    help = "Load the Fall 2026 NUST-shaped MOCK dataset (MOCK ONLY)."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true",
                            help="delete exactly this fixture's rows first")
        parser.add_argument("--export-csv", action="store_true",
                            help=f"write pilot-format CSVs to {CSV_DIR}/")
        parser.add_argument("--solve", action="store_true",
                            help="create and solve a DRAFT version for each department")
        parser.add_argument("--allow-production", action="store_true",
                            help="allow seeding a DB with DEBUG off")

    @transaction.atomic
    def handle(self, *args, **opts):
        from django.conf import settings
        if not settings.DEBUG and not opts["allow_production"]:
            raise CommandError(
                "refusing: DEBUG is off, this looks like a production database "
                "(re-run with --allow-production; MOCK data will be written)")

        data = nx.build()
        if opts["reset"]:
            self._reset()
        if opts["export_csv"]:
            self._write_csv(data)

        counts = self._load(data)
        summary = ", ".join(f"{k}={v}" for k, v in counts.items())
        self.stdout.write(self.style.SUCCESS(
            f"{nx.SEMESTER} NUST-shaped seed complete ({summary}); all timings MOCK-labelled"))
        if opts["solve"]:
            self._solve(data)

    # --- write ---------------------------------------------------------------

    def _load(self, data: dict) -> dict:
        counts = {"rooms": 0, "windows": 0, "sessions": 0, "sections": 0, "teachers": 0}
        for payload in data["rooms"]:
            room, created = Room.objects.get_or_create(
                code=payload["id"],
                defaults={"capacity": payload["capacity"], "type": payload["type"],
                          "home_dept": payload["home_dept"], "name": payload["id"]},
            )
            counts["rooms"] += created
            for window in payload.get("windows", []):
                _, made = RoomWindow.objects.get_or_create(
                    room=room, days=window["days"], start=window["start"], end=window["end"],
                    applies_to=window["applies_to"], defaults={"source": "MOCK"})
                counts["windows"] += made

        for code, department in data["sections"]:
            _, created = Section.objects.get_or_create(
                code=code, defaults={"semester": nx.SEMESTER, "department": department})
            counts["sections"] += created

        for teacher in data["teachers"]:
            _, created = seed_teacher_row(teacher["id"], teacher["department"])
            counts["teachers"] += created
            if not created:
                repair_teacher_row(teacher["id"], teacher["department"])

        dept_by_section = dict(data["sections"])
        for payload in data["sessions"]:
            dept = next((dept_by_section[s] for s in payload["section_ids"]
                         if s in dept_by_section), payload["teacher"].split("-")[2].upper())
            session, created = Session.objects.get_or_create(
                code=payload["id"],
                defaults={
                    "course": payload["course"], "duration_min": payload["duration_min"],
                    "is_merged": payload["is_merged"], "section_ids": payload["section_ids"],
                    "combined_strength": payload["combined_strength"], "teacher": payload["teacher"],
                    "required_room_type": payload["required_room_type"],
                    "windows_group": payload["windows_group"], "dept": dept,
                },
            )
            counts["sessions"] += created
            if not created and session.dept != dept:
                session.dept = dept
                session.save(update_fields=["dept"])
        return counts

    def _solve(self, data: dict) -> None:
        from scheduler.assignments_api import solve_and_store
        for dept in sorted({s for _, s in data["sections"]}):
            version, _ = TimetableVersion.objects.get_or_create(
                semester=nx.SEMESTER, department=dept, state="draft")
            placed, conflicts = solve_and_store(version)
            self.stdout.write(
                f"  {dept}: {placed} placed, {conflicts} conflicts (draft #{version.pk})")

    # --- reset ---------------------------------------------------------------

    def _reset(self) -> None:
        removed = {"sessions": 0, "rooms": 0, "sections": 0, "windows": 0}
        removed["sessions"] = Session.objects.filter(
            code__startswith=("CSE", "ECE")).delete()[0]
        for code in [r["id"] for r in nx.room_rows()]:
            room = Room.objects.filter(code=code).first()
            if room and not room.recurring_meetings.exists():
                removed["windows"] += room.window_rows.count()
                removed["rooms"] += 1
                room.delete()
        for code, _ in nx.section_rows():
            removed["sections"] += Section.objects.filter(code=code, semester=nx.SEMESTER).delete()[0]
        self.stdout.write(f"reset: {removed}")

    # --- csv -----------------------------------------------------------------

    def _write_csv(self, data: dict) -> None:
        os.makedirs(CSV_DIR, exist_ok=True)
        sheets = {
            "rooms.csv": (["room_id", "erp_id", "capacity", "type", "home_dept", "windows"],
                          nx.rooms_csv()),
            "teachers.csv": (["teacher_id", "name", "department", "email"], nx.teachers_csv()),
            "sessions.csv": (["session_id", "course", "duration_min", "teacher", "section_ids",
                              "combined_strength", "is_merged", "required_room_type", "windows_group"],
                             nx.sessions_csv()),
        }
        for filename, (header, rows) in sheets.items():
            path = os.path.join(CSV_DIR, filename)
            with open(path, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=header)
                writer.writeheader()
                writer.writerows(rows)
            self.stdout.write(f"  wrote {path} ({len(rows)} rows)")
        del data  # the csv_*() builders are the source; the dict is only for the counts above
