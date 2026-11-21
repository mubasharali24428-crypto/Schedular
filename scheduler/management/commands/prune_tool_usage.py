"""Trim the AI tool-usage log (L-8): rows that only exist for analytics.

Every assistant tool call writes a `ToolUsageLog` row and nothing ever deleted
one, so the table grows with every conversation and never shrinks. This is the
counterpart of `prune_conversations` for that table.

    python manage.py prune_tool_usage --days 90            # dry-run (default)
    python manage.py prune_tool_usage --days 90 --confirm

Dry-run is the default and `--days` is mandatory: there is no setting to fall
back on, so a scheduled invocation cannot guess a window.
"""
from __future__ import annotations

from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from scheduler.models_ai_conversation import ToolUsageLog


class Command(BaseCommand):
    help = "Delete AI tool-usage rows older than a retention window (dry-run by default)."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, required=True,
                            help="age in days; older rows are eligible")
        parser.add_argument("--confirm", action="store_true",
                            help="actually delete; without this the command only reports")

    def handle(self, *args, **options):
        days = options["days"]
        if days < 1:
            raise CommandError("--days must be at least 1")
        cutoff = timezone.now() - timedelta(days=days)
        doomed = ToolUsageLog.objects.filter(timestamp__lt=cutoff)
        count = doomed.count()
        if not options["confirm"]:
            self.stdout.write(
                f"DRY RUN: {count} tool-usage row(s) older than {days} days "
                f"(before {cutoff:%Y-%m-%d %H:%M}) would be deleted. "
                "Re-run with --confirm to delete.")
            return
        deleted, _ = doomed.delete()
        self.stdout.write(self.style.SUCCESS(
            f"Deleted {deleted} tool-usage row(s) older than {days} days "
            f"(before {cutoff:%Y-%m-%d %H:%M})."))
