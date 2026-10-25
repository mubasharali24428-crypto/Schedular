"""Phase 4.1 — bulk CSV section import (default dry-run: report only, zero writes)."""
import csv
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from scheduler.models_audit import AuditLog, audit_entry
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion

HEADER = ["section_id", "semester", "department"]


def validate_row(row, n):
    """CSV dict -> (parsed, '') or (None, reason); first failure wins."""
    code = (row.get("section_id") or "").strip()
    if not code:
        return None, f"row {n} (?): section_id must be non-empty"
    if len(code) > 32:
        return None, f"row {n} ({code[:20]}…): section_id exceeds 32 characters"
    semester = (row.get("semester") or "").strip()
    if not semester:
        return None, f"row {n} ({code}): semester must be non-empty"
    if len(semester) > 16:
        return None, f"row {n} ({code}): semester exceeds 16 characters"
    dept = (row.get("department") or "").strip()
    if not dept:
        return None, f"row {n} ({code}): department must be non-empty"
    if len(dept) > 32:
        return None, f"row {n} ({code}): department exceeds 32 characters"
    return {"section_id": code, "semester": semester, "department": dept}, ""


class Command(BaseCommand):
    help = "Bulk import sections from CSV (default dry-run: report only, zero writes)."

    def add_arguments(self, parser):
        parser.add_argument("csv_path")
        parser.add_argument("--confirm", action="store_true", help="write validated rows")
        parser.add_argument("--allow-published", action="store_true")
        parser.add_argument("--actor", default="cli")

    def handle(self, *args, **opts):
        self.stdout.write("BACKUP REMINDER: dump the DB first, e.g. sqlite3 db.sqlite3 .dump > sections_backup.sql")
        with open(opts["csv_path"], newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != HEADER:
                raise CommandError(f"bad header {reader.fieldnames} (want {HEADER})")
            ok, bad = [], []
            for i, row in enumerate(reader, start=2):
                parsed, reason = validate_row(row, i)
                if reason:
                    bad.append(reason)
                    self.stdout.write(f"REJECT {reason}")
                else:
                    ok.append(parsed)
                    self.stdout.write(f"OK row {i} ({parsed['section_id']}): {parsed['semester']}/{parsed['department']}")
            self.stdout.write(f"{len(ok)} ok, {len(bad)} rejected of {len(ok) + len(bad)} rows")
        if not opts["confirm"]:
            return self.stdout.write("dry-run only — zero writes (re-run with --confirm to write)")
        from scheduler.import_batch import begin, finalize, stamp
        with transaction.atomic():
            if (not opts["allow_published"]
                    and TimetableVersion.objects.select_for_update().filter(state="published").exists()):
                raise CommandError("refusing: a published version exists (re-run with --allow-published)")
            batch = begin("sections", created_by=opts["actor"])
            for p in ok:
                prior = Section.objects.filter(code=p["section_id"]).first()
                before = None
                if prior is not None:
                    before = {"semester": prior.semester, "department": prior.department}
                    Section.objects.filter(pk=prior.pk).update(semester=p["semester"],
                                                               department=p["department"])
                    stamp(batch, "Section", prior.pk, "update", before)
                else:
                    section = Section.objects.create(code=p["section_id"], semester=p["semester"],
                                                     department=p["department"])
                    stamp(batch, "Section", section.pk, "create")
                AuditLog.objects.create(**audit_entry(actor="import_sections", action="import",
                    entity="Section", entity_id=p["section_id"],
                    note=f"semester={p['semester']} dept={p['department']}"))
            finalize(batch, len(ok), len(bad))
        self.stdout.write(self.style.SUCCESS(f"wrote {len(ok)} sections, skipped {len(bad)} rejected (batch #{batch.pk})"))
