"""Load the owner-supplied test faculty inventory (7 rooms + 5 labs, MOCK windows).

    python manage.py seed_faculty_rooms
    python manage.py seed_faculty_rooms --dept CSE --semester 2026-ODD

Idempotent: existing rooms are left alone unless `--update` is passed, and
windows are matched by (room, days, start, end, label). Every row is test data:
the lab window is `MOCK:` and `source=MOCK` until official timings arrive.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from scheduler import faculty_seed
from scheduler.models import Room
from scheduler.models_windows import RoomWindow


class Command(BaseCommand):
    help = "Load the test faculty inventory: 7 first-floor rooms + 5 labs (MOCK lab windows)."

    def add_arguments(self, parser):
        parser.add_argument("--allow-production", action="store_true",
                            help="allow seeding a DB with DEBUG off (default: refuse)")
        parser.add_argument("--dept", default=faculty_seed.DEPARTMENT,
                            help=f"home department code (default {faculty_seed.DEPARTMENT})")
        parser.add_argument("--semester", default=faculty_seed.SEMESTER,
                            help=f"semester stamped on windows (default {faculty_seed.SEMESTER})")
        parser.add_argument("--update", action="store_true",
                            help="refresh name/capacity/type/home_dept on existing seed rooms")

    @transaction.atomic
    def handle(self, *args, **options):
        from django.conf import settings
        from django.db import connection
        from scheduler.management.commands._seed_guard import require_seedable

        require_seedable("seed_faculty_rooms", debug=settings.DEBUG,
                         db_name=connection.settings_dict.get("NAME"),
                         allow_production=options.get("allow_production", False))
        dept = (options["dept"] or "").strip()
        semester = (options["semester"] or "").strip()
        if not dept:
            raise CommandError("--dept must be a non-empty department code")
        if not semester:
            raise CommandError("--semester must be non-empty")

        counts = {"rooms": 0, "rooms_updated": 0, "rooms_existing": 0,
                  "windows": 0, "windows_existing": 0, "wrong_dept": 0}

        for payload in faculty_seed.ROOMS:
            room, created = Room.objects.get_or_create(
                code=payload["code"],
                defaults={
                    "name": payload["name"],
                    "capacity": payload["capacity"],
                    "type": payload["type"],
                    "home_dept": dept,
                },
            )
            if created:
                counts["rooms"] += 1
            elif room.home_dept != dept:
                # Never re-home an existing room on a seed run: that would move
                # another department's resource without saying so.
                counts["wrong_dept"] += 1
                self.stdout.write(self.style.WARNING(
                    f"SKIP {room.code}: already exists for {room.home_dept!r}, not {dept!r}"))
                continue
            elif options["update"]:
                changed = [field for field in ("name", "capacity", "type")
                           if getattr(room, field) != payload[field]]
                for field in changed:
                    setattr(room, field, payload[field])
                if changed:
                    room.save(update_fields=changed)
                    counts["rooms_updated"] += 1
            else:
                counts["rooms_existing"] += 1

            for window in faculty_seed.windows_for(payload):
                _, made = RoomWindow.objects.get_or_create(
                    room=room,
                    days=window["days"],
                    start=window["start"],
                    end=window["end"],
                    applies_to=window["applies_to"],
                    defaults={
                        "department": dept,
                        "semester": semester,
                        "source": window["source"],
                        "is_official": False,
                        "last_updated_by": "seed_faculty_rooms",
                    },
                )
                counts["windows" if made else "windows_existing"] += 1

        self.stdout.write(self.style.SUCCESS(
            "faculty inventory: "
            f"{counts['rooms']} rooms created, {counts['rooms_updated']} updated, "
            f"{counts['rooms_existing']} left alone; "
            f"{counts['windows']} lab windows created, {counts['windows_existing']} already present"
            + (f"; {counts['wrong_dept']} skipped (different department)" if counts["wrong_dept"] else "")
        ))
