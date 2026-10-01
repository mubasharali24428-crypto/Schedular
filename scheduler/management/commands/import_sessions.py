"""P15 — bulk CSV sessions import (default dry-run: report only, zero writes)."""
import csv
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from scheduler.models import Session
from scheduler.models_audit import AuditLog, audit_entry
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion

HEADER = ["session_id", "course", "duration_min", "teacher", "section_ids",
          "combined_strength", "is_merged", "required_room_type", "windows_group"]
# Groups the solver can match: RoomWindow.applies_to suffixes seen in seeds and
# fixtures (solver/windows.py group_of strips MOCK:/OFFICIAL: and lowercases).
KNOWN_GROUPS = ("freshers", "seniors", "gen-lab", "all")


def validate_row(row, n):
    """CSV dict -> (parsed, '') or (None, reason); first failure wins, reasons never empty."""
    code = (row.get("session_id") or "").strip()
    if not code:
        return None, f"row {n} (?): session_id must be non-empty"
    course = (row.get("course") or "").strip()
    if not course:
        return None, f"row {n} ({code}): course must be non-empty"
    teacher = (row.get("teacher") or "").strip()
    if not teacher:
        return None, f"row {n} ({code}): teacher must be non-empty"
    dur_raw = (row.get("duration_min") or "").strip()
    if not dur_raw.isdigit() or not 60 <= int(dur_raw) <= 180 or int(dur_raw) % 30:
        return None, f"row {n} ({code}): bad duration_min {dur_raw!r} (60-180 on the 30-min grid)"
    sections = [s.strip() for s in (row.get("section_ids") or "").split(";") if s.strip()]
    if not sections:
        return None, f"row {n} ({code}): section_ids needs >= 1 code (SEC1;SEC2)"
    strength_raw = (row.get("combined_strength") or "").strip()
    if not strength_raw.isdigit() or int(strength_raw) < 1:
        return None, f"row {n} ({code}): bad combined_strength {strength_raw!r} (integer >= 1)"
    merged_raw = (row.get("is_merged") or "").strip().lower()
    if merged_raw not in ("true", "false"):
        return None, f"row {n} ({code}): bad is_merged {(row.get('is_merged') or '').strip()!r} (true/false only)"
    room_type = (row.get("required_room_type") or "").strip()
    if room_type not in ("", "theory", "lab"):
        return None, f"row {n} ({code}): bad required_room_type {room_type!r} (empty/theory/lab only)"
    group = (row.get("windows_group") or "").strip()
    if group and group.lower() not in KNOWN_GROUPS:
        return None, f"row {n} ({code}): unknown windows_group {group!r} (empty or one of {list(KNOWN_GROUPS)})"
    return {"session_id": code, "course": course, "duration_min": int(dur_raw), "teacher": teacher,
            "section_ids": sections, "combined_strength": int(strength_raw),
            "is_merged": merged_raw == "true", "required_room_type": room_type or None,
            "windows_group": group or None}, ""


class Command(BaseCommand):
    help = "Bulk import sessions (+ auto-create sections) from CSV (default dry-run: report only, zero writes)."

    def add_arguments(self, parser):
        parser.add_argument("csv_path")
        parser.add_argument("--confirm", action="store_true", help="write validated rows")
        parser.add_argument("--allow-published", action="store_true")
        parser.add_argument("--semester", default="import")
        parser.add_argument("--department", default="import")

    def handle(self, *args, **opts):
        self.stdout.write("BACKUP REMINDER: dump the DB first, e.g. sqlite3 db.sqlite3 .dump > sessions_backup.sql")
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
                    self.stdout.write(f"OK row {i} ({parsed['session_id']}): "
                                      f"{parsed['duration_min']}min {';'.join(parsed['section_ids'])} "
                                      f"teacher={parsed['teacher']}")
            self.stdout.write(f"{len(ok)} ok, {len(bad)} rejected of {len(ok) + len(bad)} rows")
            teachers = sorted({p["teacher"] for p in ok})
            self.stdout.write(f"{len(teachers)} distinct teachers: {', '.join(teachers) or 'none'}")
        if not opts["confirm"]:
            return self.stdout.write("dry-run only — zero writes (re-run with --confirm to write)")
        if TimetableVersion.objects.filter(state="published").exists() and not opts["allow_published"]:
            raise CommandError("refusing: a published version exists (re-run with --allow-published)")
        for p in ok:
            with transaction.atomic():
                Session.objects.update_or_create(code=p["session_id"], defaults={
                    "course": p["course"], "duration_min": p["duration_min"], "teacher": p["teacher"],
                    "section_ids": p["section_ids"], "combined_strength": p["combined_strength"],
                    "is_merged": p["is_merged"], "required_room_type": p["required_room_type"],
                    "windows_group": p["windows_group"]})
                for sec in p["section_ids"]:
                    Section.objects.get_or_create(code=sec, defaults={"semester": opts["semester"],
                                                                      "department": opts["department"]})
                AuditLog.objects.create(**audit_entry(actor="import_sessions", action="import", entity="Session",
                    entity_id=p["session_id"], note=f"course={p['course']} dur={p['duration_min']} "
                    f"secs={';'.join(p['section_ids'])} strength={p['combined_strength']} "
                    f"merged={p['is_merged']} teacher={p['teacher']}"))
        self.stdout.write(self.style.SUCCESS(f"wrote {len(ok)} sessions, skipped {len(bad)} rejected"))
