"""Delete audit rows older than N days: the only deletion path the append-only log allows (R4.1).

    python manage.py purge_audit --days 365 [--dry-run]

Purging the oldest rows keeps the remaining chain verifiable (verification starts at the oldest
surviving row).
"""
from django.core.management.base import BaseCommand, CommandError

from export.audit_retention import retention_cutoff, select_for_delete
from scheduler.models_audit import AuditLog


class Command(BaseCommand):
    help = "Delete AuditLog rows older than --days."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, required=True)
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, days, dry_run, **opts):
        if days < 1:
            raise CommandError("--days must be at least 1")
        doomed = select_for_delete(AuditLog.objects.for_retention(), retention_cutoff(days))
        count = doomed.count()
        if not dry_run:
            doomed.delete()
        self.stdout.write(f"{'would delete' if dry_run else 'deleted'} {count} audit rows older than {days} days")
