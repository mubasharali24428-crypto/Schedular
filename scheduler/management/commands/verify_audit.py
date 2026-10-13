"""Check the audit log's hash chain (R4.1). Exit 0 = intact, 2 = tampering, naming the first bad row.

    python manage.py verify_audit

Run it from cron or after restoring a backup. See scheduler/models_audit.py for what the chain
can and cannot detect.
"""
import sys

from django.core.management.base import BaseCommand

from scheduler.models_audit import AuditLog, verify_chain


class Command(BaseCommand):
    help = "Verify the AuditLog hash chain; exit 2 on tampering."

    def handle(self, *args, **opts):
        bad = verify_chain()
        if bad:
            self.stdout.write(f"FAIL: audit row {bad[0]}: {bad[1]}")
            sys.exit(2)
        self.stdout.write(f"ok: {AuditLog.objects.count()} audit rows, chain intact")
