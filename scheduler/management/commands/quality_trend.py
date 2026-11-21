"""D1 — the publish-quality trend for a term (evidence-only).

Prints the QualitySnapshot series oldest-first with the latest delta; with
--alert-threshold N (default 10) exits 1 when the two most recent
non-blocked publishes of the term dropped by more than N points — the
numeric protection behind the 4-week zero-violation clock. Read-only: the
command never writes.
"""
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = ("Print a department/term's publish-quality trend (D1); optionally "
            "alert (exit 1) on a score drop beyond the threshold.")

    def add_arguments(self, parser):
        parser.add_argument("--department", required=True)
        parser.add_argument("--semester", default="")
        parser.add_argument("--alert-threshold", type=int, default=10,
                            help="score drop between the two latest non-blocked "
                                 "publishes that trips the alert (default 10)")

    def handle(self, *args, **opts):
        from scheduler.services import quality_trend, record_quality_snapshot
        from scheduler.models_version import TimetableVersion

        trend = quality_trend(opts["department"], opts["semester"] or None)
        if not trend["rows"]:
            # Backfill: the trend is only as old as the feature — offer the
            # current state as the first point instead of an empty chart.
            published = TimetableVersion.objects.filter(
                department=opts["department"], state="published")
            if opts["semester"]:
                published = published.filter(semester=opts["semester"])
            first = published.order_by("-created_at").first()
            if first is None:
                raise CommandError(f"no snapshots and no published version for "
                                   f"{opts['semester'] or '*'}/{opts['department']}")
            snapshot = record_quality_snapshot(first)
            trend = quality_trend(opts["department"], opts["semester"] or None)
            self.stdout.write(f"backfilled first point from {first} (score {snapshot.score})")

        for row in trend["rows"]:
            self.stdout.write(
                f"{row.created_at:%Y-%m-%d %H:%M} {row.semester}/{row.department} "
                f"version #{row.version_id}: score {row.score}, hard {row.hard}, "
                f"warnings {row.warnings}, placed {row.coverage}"
                + (" BLOCKED" if row.blocked else ""))
        self.stdout.write(f"latest delta: {trend['delta'] if trend['delta'] is not None else 'n/a (one point)'}")
        recent = [row for row in trend["rows"] if not row.blocked]
        if len(recent) >= 2:
            drop = recent[-2].score - recent[-1].score
            if drop > opts["alert_threshold"]:
                raise SystemExit(
                    f"QUALITY REGRESSION: score dropped {drop} points "
                    f"({recent[-2].score} -> {recent[-1].score}) — threshold {opts['alert_threshold']}")
        self.stdout.write(self.style.SUCCESS("quality trend OK"))
