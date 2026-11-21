"""2.6 — email every teacher their week ahead from the published snapshot.

Cron-able: `python manage.py teacher_digest` (weekly is the intended cadence).
For each published version, each teacher's own blocks are emailed with CSV +
ICS attachments via `export.weekly_email.send_weekly` — the same machinery the
operator's manual one-liner used, now addressed per teacher.

Gates, in order: the NOTIFY_ON_DIGEST master switch, then each recipient's
matrix row (weekly_digest × email). A teacher with no user account (a session
names someone who never logged in) is skipped, not emailed into the void.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand

from export.weekly_email import send_weekly
from scheduler.views_ui import _export_provenance, provenance_line

from scheduler import services
from scheduler.models_version import TimetableVersion


class Command(BaseCommand):
    help = "Email every teacher their blocks from the published snapshot (CSV + ICS)"

    def add_arguments(self, parser):
        parser.add_argument("--semester", default="",
                            help="only versions in this semester (default: all published)")
        parser.add_argument("--department", default="",
                            help="only versions in this department (default: all published)")

    def handle(self, *args, **options):
        if not services.notify_master_on("weekly_digest"):
            self.stdout.write("disabled by NOTIFY_ON_DIGEST")
            return
        versions = TimetableVersion.objects.filter(state="published").order_by("id")
        if options["semester"]:
            versions = versions.filter(semester=options["semester"])
        if options["department"]:
            versions = versions.filter(department=options["department"])
        if not versions.exists():
            self.stdout.write("no published versions — nothing to digest")
            return
        total_sent, total_skipped = 0, 0
        for version in versions:
            label = f"{version.semester}/{version.department}"
            sent = skipped = 0
            for teacher, rows in sorted(services.digest_teachers(version).items()):
                subject = f"{label} — your week ahead ({len(rows)} blocks)"
                for user in services.users_for_teacher(teacher):
                    if not services.notify_wants(user, "weekly_digest", "email"):
                        skipped += 1
                        continue
                    result = send_weekly(rows, subject, [user.email],
                                         provenance_line=provenance_line(
                                             _export_provenance(department=version.department)))
                    if result["sent"]:
                        sent += 1
                        # The in-app half rides along (email=None: the email
                        # itself was just sent; this is the inbox receipt).
                        services.deliver_notification(
                            user, "weekly_digest",
                            title=f"Weekly digest sent: {len(rows)} blocks — {label}",
                            body="Your week-ahead email is in your inbox (CSV + ICS attached).",
                            url="/my/")
                    else:
                        skipped += 1
            note = f"{label}: digest sent to {sent}, skipped {skipped}"
            services.audit("notify_digest", "TimetableVersion", version.pk, note)
            self.stdout.write(note)
            total_sent, total_skipped = total_sent + sent, total_skipped + skipped
        self.stdout.write(f"done: {total_sent} sent, {total_skipped} skipped")
