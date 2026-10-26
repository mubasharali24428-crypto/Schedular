"""Phase 7.5 — run the engine-delta bench (heuristic vs cpsat) on demand."""
from django.core.management.base import BaseCommand

from scheduler.bench_engines import record_engine_deltas


class Command(BaseCommand):
    help = ("Solve every sample fixture with both engines and record the quality "
            "deltas into bench/engine-deltas-latest.json (+ JSONL history). "
            "The 5.6 default-engine flip reads this evidence.")

    def add_arguments(self, parser):
        parser.add_argument("--quiet", action="store_true",
                            help="print only the verdict line")

    def handle(self, *args, **opts):
        run = record_engine_deltas()
        if not opts["quiet"]:
            for row in run["cases"]:
                d = row["deltas"]
                self.stdout.write(
                    f"{row['case']}: heuristic {row['engines']['heuristic']['placed']}p/"
                    f"{row['engines']['heuristic']['conflicts']}c, "
                    f"cpsat {row['engines']['cpsat']['placed']}p/"
                    f"{row['engines']['cpsat']['conflicts']}c "
                    f"(delta {d['placed']:+}p/{d['conflicts']:+}c) — "
                    + ("GREEN" if row["cpsat_better"] else "RED"))
        self.stdout.write(self.style.SUCCESS(
            f"engine deltas {'all green' if run['all_green'] else 'NOT all green'} "
            f"({len(run['cases'])} cases)"))
        if not run["all_green"]:
            raise SystemExit(1)
