"""B2 — publish-day autopilot (evidence-only).

For every department with a published snapshot (or --department), mint a fresh
draft, solve it with the published version's engine + weights, run the pre-publish
lint and the publish scorecard, and notify the department's HODs with the draft
link. It NEVER publishes — approval stays the two-gate human flow; this command
only makes the weekly preparation cycle mechanical.

Refuses under SCHED_READ_ONLY, and departments without a published snapshot are
skipped with a line — the autopilot maintains a live department, it does not
invent one. Schedulable via cron like bench_engines.
"""
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from scheduler.models_version import AppUser, TimetableVersion


class Command(BaseCommand):
    help = ("Solve → lint → scorecard → notify per published department. "
            "Evidence-only: creates a draft, never publishes.")

    def add_arguments(self, parser):
        parser.add_argument("--department", action="append", default=[],
                            help="restrict to these departments (repeatable; default = all published)")
        parser.add_argument("--semester", default="", help="restrict to one semester label")
        parser.add_argument("--dry-run", action="store_true",
                            help="report what would run; create nothing, notify nobody")
        parser.add_argument("--no-notify", action="store_true",
                            help="skip the inbox notifications (drafts are still created)")

    def handle(self, *args, **opts):
        if getattr(settings, "SCHED_READ_ONLY", False):
            raise CommandError("SCHED_READ_ONLY is on — autopilot writes drafts, refusing")

        published = TimetableVersion.objects.filter(state="published").order_by("department", "-created_at")
        if opts["semester"]:
            published = published.filter(semester=opts["semester"])
        if opts["department"]:
            published = published.filter(department__in=opts["department"])
        latest: dict[str, TimetableVersion] = {}
        for version in published:
            latest.setdefault(version.department, version)  # -created_at keeps the newest
        if not latest:
            raise CommandError("no published snapshot matches — autopilot maintains a live department, it does not invent one")

        from scheduler import services
        from scheduler.assignments_api import solve_and_store
        from django.urls import reverse

        summary = []
        for department in sorted(latest):
            source = latest[department]
            line = (f"{source.semester}/{department}: ")
            if opts["dry_run"]:
                line += "would mint a draft from the published snapshot and notify HODs"
                self.stdout.write(line)
                summary.append({"department": department, "dry_run": True})
                continue
            draft = TimetableVersion.objects.create(
                semester=source.semester, department=department, state="draft",
                engine=source.engine, weights=source.weights)
            placed, conflicts = solve_and_store(draft)
            lint = services.lint_draft(draft)
            scorecard = services.publish_scorecard(draft)
            counts = lint["counts"]
            lint_issues = (counts["room_conflicts"] + counts["instructor_conflicts"]
                           + counts["student_conflicts"] + counts["warnings"]
                           + len(lint["rule_issues"]))
            if not opts["no_notify"]:
                recipients = AppUser.objects.filter(
                    department=department, role__in=("hod", "admin")).exclude(user__isnull=True)
                notified = 0
                for profile in recipients:
                    outcome = services.deliver_notification(
                        profile.user, "autopilot",
                        title=f"Autopilot draft ready for {source.semester}/{department}",
                        body=(f"{placed} placed, {conflicts} conflicts, scorecard "
                              f"{scorecard['score']}/100"
                              + (" (BLOCKED — hard violations)" if scorecard["blocked"] else "")
                              + f", lint issues {lint_issues} — review and publish."),
                        url=reverse("ui:publish_page"))
                    if not outcome.startswith("skipped"):
                        notified += 1
            else:
                notified = 0
            line += (f"draft #{draft.pk} placed {placed}, conflicts {conflicts}, "
                     f"scorecard {scorecard['score']}/100"
                     + (" BLOCKED" if scorecard["blocked"] else "")
                     + f", lint issues {lint_issues}, HODs notified {notified}")
            self.stdout.write(line)
            summary.append({"department": department, "draft": draft.pk, "placed": placed,
                            "conflicts": conflicts, "score": scorecard["score"],
                            "blocked": scorecard["blocked"], "notified": notified})
        self.stdout.write(self.style.SUCCESS(
            f"autopilot {'dry-run' if opts['dry_run'] else 'complete'}: {len(summary)} department(s)"))
