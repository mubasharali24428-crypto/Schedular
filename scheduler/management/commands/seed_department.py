"""A0 unblock — load the CSE department dataset into the database.

    python manage.py seed_department
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db import transaction

from scheduler.models import ChangeRequest, Room, Session
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.models_windows import RoomWindow
from scheduler.dept_seed import (
    ROOMS, SECTIONS, TEACHERS, SEMESTER, DEPARTMENT,
    sessions_from_courses, change_requests_for_dept
)


class Command(BaseCommand):
    help = "Load the CSE department dataset (rooms, windows, sessions, sections, teachers, requests)."

    @transaction.atomic
    def handle(self, *args, **options):
        counts = {"rooms": 0, "windows": 0, "sessions": 0, "sections": 0, "teachers": 0, "requests": 0}

        # Rooms + windows
        for payload in ROOMS:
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
        for payload in sessions_from_courses():
            session, created = Session.objects.get_or_create(
                code=payload["id"],
                defaults={
                    "course": payload["course"],
                    "duration_min": payload["duration_min"],
                    "is_merged": payload.get("is_merged", False),
                    "section_ids": payload["section_ids"],
                    "combined_strength": payload["combined_strength"],
                    "teacher": payload.get("teacher_id"),
                    "required_room_type": payload.get("required_room_type"),
                    "windows_group": payload.get("windows_group"),
                },
            )
            counts["sessions"] += created
            if not created:
                changed = []
                for field in ("teacher", "required_room_type", "windows_group"):
                    value = payload.get(field)
                    if getattr(session, field) != value:
                        setattr(session, field, value)
                        changed.append(field)
                if changed:
                    session.save(update_fields=changed)

        # Sections
        for code, department in SECTIONS:
            _, created = Section.objects.get_or_create(
                code=code, defaults={"semester": SEMESTER, "department": department}
            )
            counts["sections"] += created

        # Teachers
        for name in TEACHERS:
            _, created = AppUser.objects.get_or_create(name=name, defaults={"role": "teacher"})
            counts["teachers"] += created

        # Change requests
        for payload in change_requests_for_dept():
            _, created = ChangeRequest.objects.get_or_create(
                teacher=payload["teacher"], proposed_day=payload["proposed_day"], defaults=payload
            )
            counts["requests"] += created

        summary = ", ".join(f"{name}+{count}" for name, count in counts.items())
        self.stdout.write(self.style.SUCCESS(f"CSE department seed complete ({summary} created; existing rows left alone)"))