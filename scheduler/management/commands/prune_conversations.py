"""Delete archived assistant conversations older than a retention window.

    python manage.py prune_conversations                 # dry-run, uses the setting
    python manage.py prune_conversations --days 90       # dry-run with an override
    python manage.py prune_conversations --days 90 --confirm

Dry-run is the default. Only archived conversations are eligible; active
conversations are never touched. `SCHED_CONVERSATION_RETENTION_DAYS=0` (the
default) means keep forever, so a scheduled invocation without --days refuses
rather than guessing.
"""
from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from scheduler import services


class Command(BaseCommand):
    help = "Delete archived assistant conversations older than a retention window."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days", type=int, default=None,
            help="age in days; defaults to SCHED_CONVERSATION_RETENTION_DAYS")
        parser.add_argument(
            "--confirm", action="store_true",
            help="actually delete; without this the command only reports")

    def handle(self, *args, **options):
        days = options["days"]
        if days is None:
            days = int(getattr(settings, "SCHED_CONVERSATION_RETENTION_DAYS", 0) or 0)
        if days < 1:
            raise CommandError(
                "Retention is disabled (SCHED_CONVERSATION_RETENTION_DAYS=0); "
                "pass --days N to run a one-off prune.")
        try:
            result = services.prune_conversations(days, confirm=bool(options["confirm"]))
        except services.DomainError as exc:
            raise CommandError("; ".join(exc.errors)) from None

        cutoff = result["cutoff"].strftime("%Y-%m-%d %H:%M")
        if result["dry_run"]:
            self.stdout.write(
                f"DRY RUN: {result['count']} archived conversation(s) older than "
                f"{days} days (before {cutoff}) would be deleted.")
            if result["count"]:
                self.stdout.write(
                    f"Oldest {result['oldest']:%Y-%m-%d %H:%M}; "
                    f"newest {result['newest']:%Y-%m-%d %H:%M}.")
            self.stdout.write("Re-run with --confirm to delete.")
            return
        self.stdout.write(self.style.SUCCESS(
            f"Deleted {result['deleted']} archived conversation(s) older than "
            f"{days} days (before {cutoff})."))
