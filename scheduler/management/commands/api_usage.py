"""1.9 — read the per-version API usage counters.

The v1 freeze decision is measured, not guessed: `record_api_version_usage`
totals authenticated requests per API version per local day (both lanes —
token ninja API and session student API). This command prints the inventory:
one line per version-day, then the running total per version. The operator
compares v1's total against v2's and decides the freeze from evidence.
"""
from django.core.management.base import BaseCommand

from scheduler.models_token import ApiVersionUsage


class Command(BaseCommand):
    help = "Print per-version API usage counters (one row per version-day, then totals)."

    def handle(self, *args, **options):
        rows = list(ApiVersionUsage.objects.order_by("version", "-day"))
        if not rows:
            self.stdout.write("No API usage recorded yet.")
            return
        self.stdout.write(f"{'version':<8} {'day':<12} {'requests':>8}")
        for row in rows:
            self.stdout.write(f"{row.version:<8} {row.day.isoformat():<12} {row.count:>8}")
        for version in dict.fromkeys(row.version for row in rows):
            total = sum(row.count for row in rows if row.version == version)
            self.stdout.write(f"total {version}: {total}")
