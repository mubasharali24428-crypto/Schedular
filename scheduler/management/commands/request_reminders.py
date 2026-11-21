"""2.5 — nag Admin/HOD about change requests pending too long.

Cron-able: `python manage.py request_reminders` (daily is the intended cadence).
The sweep itself is idempotent within the cooldown window
(SCHED_REQUEST_NAG_COOLDOWN_HOURS, default 24): a request is nagged at most
once per window, so a double-fired cron cannot spam the queue owners. Requests
without a timestamp (pre-Phase-2 rows) are skipped — their age is unknown.

Knobs: SCHED_REQUEST_NAG_DAYS (default 3), SCHED_REQUEST_NAG_COOLDOWN_HOURS.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from scheduler import services


class Command(BaseCommand):
    help = ("Notify Admin/HOD about change requests pending more than "
            "SCHED_REQUEST_NAG_DAYS (default 3)")

    def add_arguments(self, parser):
        parser.add_argument("--confirm", action="store_true",
                            help="actually notify; without it, list what would fire")

    def handle(self, *args, **options):
        summary = services.pending_request_reminders(send=options["confirm"])
        stale = summary["nagged"]
        if not stale:
            self.stdout.write("no requests pending beyond the nag threshold")
            return
        days = summary["days"]
        for pk in stale:
            self.stdout.write(f"request #{pk} pending {days}+ day(s)")
        if not options["confirm"]:
            self.stdout.write("dry run — nothing notified (use --confirm)")
            return
        self.stdout.write(f"nagged deciders about {len(stale)} request(s)")
