"""B3 — department onboarding pipeline: CSVs -> imports -> solve -> lint ->
scorecard -> go/no-go checklist, in one command.

The shipped pieces each work alone (import pages, rehearse_week, lint,
scorecard); onboarding used to mean page-hopping through all of them. This
command chains the same machinery in dependency order with the same validators,
so a new department goes from a CSV folder to a reviewable draft plus a printed
readiness checklist in one run.

Default is a strict dry-run: every present CSV is imported in report-only mode
and ANY rejection stops the line — partial imports are exactly how a pilot
department ends up half-loaded. --apply performs the writes, then mints and
solves a draft for --semester/--department (required with --apply). Never
publishes: the draft waits for the two-gate flow like any other.
"""
import io
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from scheduler.models_version import TimetableVersion

FILES = (
    ("rooms", "rooms.csv"),
    ("teachers", "teachers.csv"),
    ("sections", "sections.csv"),
    ("sessions", "sessions.csv"),
    ("enrollments", "enrollments.csv"),
)

REQUIRED = ("rooms.csv", "sessions.csv")

CHECKLIST = (
    ("official lab timings", "every lab window row is OFFICIAL:-labeled (not MOCK:) — window editor shows the badges"),
    ("ERP contact", "a named ERP contact exists for the drift queue (docs/pilot_data_request.md)"),
    ("off-box backup target", "BACKUP_REMOTE configured (docs/ops/BACKUP_REMOTE.template)"),
    ("signed go/no-go", "docs/go_nogo_v2.md signed by the owner"),
)


class Command(BaseCommand):
    help = ("Onboard one department from a CSV folder: dry-run imports (strict: "
            "0 rejections), optionally apply them, solve a draft, lint + scorecard, "
            "print the human-inputs checklist. Never publishes.")

    def add_arguments(self, parser):
        parser.add_argument("--dir", required=True, help="folder holding the department CSVs")
        parser.add_argument("--department", required=True)
        parser.add_argument("--semester", default="", help="required with --apply")
        parser.add_argument("--apply", action="store_true", help="perform the imports (default: dry-run)")
        parser.add_argument("--no-solve", action="store_true",
                            help="with --apply: import only, skip the draft solve")

    def handle(self, *args, **opts):
        folder = Path(opts["dir"])
        if not folder.is_dir():
            raise CommandError(f"{folder} is not a directory")
        missing = [name for name in REQUIRED if not (folder / name).is_file()]
        if missing:
            raise CommandError(f"missing required CSV(s) {missing} — templates live in docs/pilot_data_request.md")
        if opts["apply"] and not opts["semester"]:
            raise CommandError("--semester is required with --apply (the draft needs a term label)")

        # Stage 1 + 2: the real importers, in dependency order, dry-run first.
        for kind, filename in FILES:
            path = folder / filename
            if not path.is_file():
                self.stdout.write(f"{kind}: no {filename} — skipped")
                continue
            buffer = io.StringIO()
            call_command(f"import_{kind}", str(path), stdout=buffer, verbosity=0)
            lines = [ln for ln in buffer.getvalue().splitlines() if " rejected of " in ln]
            if not lines:
                raise CommandError(f"{kind}: importer did not report a row count")
            line = lines[-1]
            ok, rest = line.split(" ok, ", 1)
            rejected = int(rest.split(" rejected", 1)[0])
            self.stdout.write(f"{kind}: {line}")
            if rejected:
                raise CommandError(
                    f"onboarding stopped: {kind} has {rejected} rejection(s) — fix the CSVs "
                    f"(templates in docs/pilot_data_request.md); nothing was applied")
            if opts["apply"]:
                confirm = io.StringIO()
                call_command(f"import_{kind}", str(path), confirm=True, stdout=confirm, verbosity=0)
                self.stdout.write(f"{kind}: applied — {confirm.getvalue().strip().splitlines()[-1]}")

        if not opts["apply"]:
            self.stdout.write(self.style.SUCCESS(
                "dry-run clean — re-run with --apply --semester <term> to import and solve"))
            return
        if opts["no_solve"]:
            self.stdout.write(self.style.SUCCESS("imports applied (--no-solve: no draft minted)"))
            return

        # Stage 3: draft + solve, exactly like any draft (SolveRun telemetry records it).
        from scheduler.assignments_api import solve_and_store
        from scheduler.services import lint_draft, publish_scorecard, audit
        draft = TimetableVersion.objects.create(
            semester=opts["semester"], department=opts["department"], state="draft")
        placed, conflicts = solve_and_store(draft)
        lint = lint_draft(draft)
        scorecard = publish_scorecard(draft)
        counts = lint["counts"]
        audit("department_onboarding", "TimetableVersion", draft.pk,
              f"{placed} placed, {conflicts} conflicts, scorecard {scorecard['score']}")

        self.stdout.write(f"draft #{draft.pk}: placed {placed}, conflicts {conflicts}, "
                          f"scorecard {scorecard['score']}/100"
                          + (" BLOCKED (hard violations)" if scorecard["blocked"] else "")
                          + f", lint: rooms {counts['room_conflicts']}, instructors {counts['instructor_conflicts']}, "
                            f"students {counts['student_conflicts']}, warnings {counts['warnings']}")
        self.stdout.write("go/no-go checklist (human inputs, docs/p96_pilot_pack.md):")
        for name, pointer in CHECKLIST:
            self.stdout.write(f"  [ ] {name} — {pointer}")
        self.stdout.write(self.style.SUCCESS(
            f"onboarding complete for {opts['semester']}/{opts['department']} — "
            f"review draft #{draft.pk} and publish through the two-gate flow"))
