"""P15 — bulk CSV sessions import (default dry-run: report only, zero writes)."""
import csv
import re

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from scheduler.models import Room, Session
from scheduler.models_audit import AuditLog, audit_entry
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion
from solver.solver import capacity_needed

HEADER = ["session_id", "course", "duration_min", "teacher", "section_ids",
          "combined_strength", "is_merged", "required_room_type", "windows_group"]
# Groups are runtime labels, never a closed list: like import_rooms, any verbatim
# MOCK:/OFFICIAL: label is accepted so P16 OFFICIAL groups stay importable.
GROUP_PREFIXES = ("MOCK:", "OFFICIAL:")


_CODE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")


def validate_row(row, n):
    """CSV dict -> (parsed, '') or (None, reason); first failure wins, reasons never empty."""
    code = (row.get("session_id") or "").strip()
    if not code:
        return None, f"row {n} (?): session_id must be non-empty"
    if not _CODE_RE.match(code):
        return None, (f"row {n} ({code[:32]}): bad session_id format "
                      "(letters/digits/_/-, max 32) — codes are echoed into "
                      "HTML/ICS exports")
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
    if group and not group.startswith(GROUP_PREFIXES):
        return None, f"row {n} ({code}): unknown windows_group {group!r} (empty or a MOCK:/OFFICIAL: label)"
    return {"session_id": code, "course": course, "duration_min": int(dur_raw), "teacher": teacher,
            "section_ids": sections, "combined_strength": int(strength_raw),
            "is_merged": merged_raw == "true", "required_room_type": room_type or None,
            "windows_group": group or None}, ""


def capacity_warning(parsed, rooms, n):
    """One WARN line when no imported room of the required type can seat the block.

    Merged sessions reserve `combined_strength` + 10% (the solver's rule), so a
    merged 60 needs 66 seats. Warns only — the row is still accepted; the point is
    to stop a package that imports cleanly from failing at solve time.
    """
    needed = capacity_needed(parsed)
    wanted = parsed["required_room_type"]
    capacities = [cap for rtype, cap in rooms if not wanted or rtype == wanted]
    if not capacities or needed <= max(capacities):
        return None
    largest = max(capacities)
    kind = wanted or "any"
    label = (f"{parsed['combined_strength']} + 10% merge buffer" if parsed["is_merged"]
             else str(parsed["combined_strength"]))
    return (f"WARN row {n} ({parsed['session_id']}): needs {needed} seats ({label}) "
            f"but the largest {kind} room holds {largest} — split the merge or add capacity")


class Command(BaseCommand):
    help = "Bulk import sessions (+ auto-create sections) from CSV (default dry-run: report only, zero writes)."

    def add_arguments(self, parser):
        parser.add_argument("csv_path")
        parser.add_argument("--confirm", action="store_true", help="write validated rows")
        parser.add_argument("--allow-published", action="store_true")
        parser.add_argument("--semester", default="import")
        parser.add_argument("--department", default="import")
        parser.add_argument("--actor", default="cli")  # 4.3: who drove the import

    def handle(self, *args, **opts):
        self.stdout.write("BACKUP REMINDER: dump the DB first, e.g. sqlite3 db.sqlite3 .dump > sessions_backup.sql")
        with open(opts["csv_path"], newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != HEADER:
                raise CommandError(f"bad header {reader.fieldnames} (want {HEADER})")
            ok, bad = [], []
            rooms = list(Room.objects.values_list("type", "capacity"))
            warnings = 0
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
                    warning = capacity_warning(parsed, rooms, i)
                    if warning:
                        warnings += 1
                        self.stdout.write(self.style.WARNING(warning))
            self.stdout.write(f"{len(ok)} ok, {len(bad)} rejected of {len(ok) + len(bad)} rows")
            self.stdout.write(f"{warnings} capacity warning(s)")
            teachers = sorted({p["teacher"] for p in ok})
            self.stdout.write(f"{len(teachers)} distinct teachers: {', '.join(teachers) or 'none'}")
        if not opts["confirm"]:
            return self.stdout.write("dry-run only — zero writes (re-run with --confirm to write)")
        # 4.3: one transaction owns the complete import and its batch ledger.
        from scheduler.import_batch import begin, finalize, stamp
        with transaction.atomic():
            if (not opts["allow_published"]
                    and TimetableVersion.objects.select_for_update().filter(state="published").exists()):
                raise CommandError("refusing: a published version exists (re-run with --allow-published)")
            batch = begin("sessions", created_by=opts["actor"])
            for p in ok:
                prior = Session.objects.filter(code=p["session_id"]).first()
                before = None
                if prior is not None:
                    before = {"course": prior.course, "duration_min": prior.duration_min,
                              "teacher": prior.teacher, "section_ids": list(prior.section_ids),
                              "combined_strength": prior.combined_strength,
                              "is_merged": prior.is_merged,
                              "required_room_type": prior.required_room_type,
                              "windows_group": prior.windows_group}
                Session.objects.update_or_create(code=p["session_id"], defaults={
                    "course": p["course"], "duration_min": p["duration_min"], "teacher": p["teacher"],
                    "section_ids": p["section_ids"], "combined_strength": p["combined_strength"],
                    "is_merged": p["is_merged"], "required_room_type": p["required_room_type"],
                    "windows_group": p["windows_group"]})
                stamp(batch, "Session", prior.pk if prior else Session.objects.get(code=p["session_id"]).pk,
                      "update" if before else "create", before)
                for sec in p["section_ids"]:
                    sec_prior = Section.objects.filter(code=sec).first()
                    sec_defaults = {"semester": opts["semester"], "department": opts["department"]}
                    if sec_prior is not None:
                        before_sec = {"semester": sec_prior.semester, "department": sec_prior.department}
                        Section.objects.filter(pk=sec_prior.pk).update(**sec_defaults)
                        stamp(batch, "Section", sec_prior.pk, "update", before_sec)
                    else:
                        section = Section.objects.create(code=sec, **sec_defaults)
                        stamp(batch, "Section", section.pk, "create")
                AuditLog.objects.create(**audit_entry(actor="import_sessions", action="import", entity="Session",
                    entity_id=p["session_id"], note=f"course={p['course']} dur={p['duration_min']} "
                    f"secs={';'.join(p['section_ids'])} strength={p['combined_strength']} "
                    f"merged={p['is_merged']} teacher={p['teacher']}"))
            finalize(batch, len(ok), len(bad))
        self.stdout.write(self.style.SUCCESS(f"wrote {len(ok)} sessions, skipped {len(bad)} rejected (batch #{batch.pk})"))
