"""Phase 4.1 — bulk CSV enrollment import (default dry-run: report only, zero writes).

One row per (student, section, session) enrollment, ERP-shaped: the student
fields upsert the Student (created on first sight), then the enrollment links
it to an existing Section + Session. Rows are DB-aware at validate time (an
unknown section/session is a REJECT with the fix named) and run the 4.5 clash
check: a published-timetable overlap with the student's other enrollments
rejects the row — pass --allow-clashes to record it anyway.
"""
import csv
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from scheduler.models import Session, Student, StudentEnrollment
from scheduler.models_audit import AuditLog, audit_entry
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion

HEADER = ["roll_number", "erp_id", "name", "department", "semester", "year",
          "section_id", "session_id"]


def validate_row(row, n):
    """CSV dict -> (parsed, '') or (None, reason); first failure wins."""
    roll = (row.get("roll_number") or "").strip()
    if not roll:
        return None, f"row {n} (?): roll_number must be non-empty"
    if len(roll) > 32:
        return None, f"row {n} ({roll[:20]}…): roll_number exceeds 32 characters"
    erp_id = (row.get("erp_id") or "").strip()
    if not erp_id:
        return None, f"row {n} ({roll}): erp_id must be non-empty"
    if len(erp_id) > 64:
        return None, f"row {n} ({roll}): erp_id exceeds 64 characters"
    name = (row.get("name") or "").strip()
    if not name:
        return None, f"row {n} ({roll}): name must be non-empty"
    if len(name) > 128:
        return None, f"row {n} ({roll}): name exceeds 128 characters"
    dept = (row.get("department") or "").strip()
    if not dept:
        return None, f"row {n} ({roll}): department must be non-empty"
    if len(dept) > 32:
        return None, f"row {n} ({roll}): department exceeds 32 characters"
    semester = (row.get("semester") or "").strip()
    if not semester:
        return None, f"row {n} ({roll}): semester must be non-empty"
    if len(semester) > 16:
        return None, f"row {n} ({roll}): semester exceeds 16 characters"
    year = (row.get("year") or "").strip()
    if not year.isdigit() or not 1 <= int(year) <= 6:
        return None, f"row {n} ({roll}): bad year {year!r} (integer 1-6)"
    section = (row.get("section_id") or "").strip()
    if not section:
        return None, f"row {n} ({roll}): section_id must be non-empty"
    if len(section) > 32:
        return None, f"row {n} ({roll}): section_id exceeds 32 characters"
    session = (row.get("session_id") or "").strip()
    if not session:
        return None, f"row {n} ({roll}): session_id must be non-empty"
    if len(session) > 32:
        return None, f"row {n} ({roll}): session_id exceeds 32 characters"
    return {"roll_number": roll, "erp_id": erp_id,
            "name": name, "department": dept, "semester": semester,
            "year": int(year), "section_id": section, "session_id": session}, ""


class Command(BaseCommand):
    help = ("Bulk import student enrollments from CSV (default dry-run: report only, "
            "zero writes). Rejects published-timetable clashes unless --allow-clashes.")

    def add_arguments(self, parser):
        parser.add_argument("csv_path")
        parser.add_argument("--confirm", action="store_true", help="write validated rows")
        parser.add_argument("--allow-clashes", action="store_true",
                            help="record clashing enrollments instead of rejecting them")
        parser.add_argument("--allow-published", action="store_true",
                            help="override the normal published-version write guard")
        parser.add_argument("--actor", default="cli")

    def handle(self, *args, **opts):
        self.stdout.write("BACKUP REMINDER: dump the DB first, e.g. sqlite3 db.sqlite3 .dump > enrollments_backup.sql")
        from scheduler.services import enrollment_clashes
        sections = set(Section.objects.values_list("code", flat=True))
        sessions = set(Session.objects.values_list("code", flat=True))
        with open(opts["csv_path"], newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != HEADER:
                raise CommandError(f"bad header {reader.fieldnames} (want {HEADER})")
            ok, bad = [], []
            planned: dict[str, set[str]] = {}
            planned_erp: dict[str, str] = {}
            for i, row in enumerate(reader, start=2):
                parsed, reason = validate_row(row, i)
                if reason:
                    bad.append(reason)
                    self.stdout.write(f"REJECT {reason}")
                    continue
                erp_owner = (Student.objects.filter(erp_id=parsed["erp_id"])
                             .values_list("roll_number", flat=True).first())
                if ((erp_owner and erp_owner != parsed["roll_number"])
                        or planned_erp.get(parsed["erp_id"], parsed["roll_number"])
                        != parsed["roll_number"]):
                    reason = (f"row {i} ({parsed['roll_number']}): erp_id "
                              f"{parsed['erp_id']!r} belongs to another student")
                elif parsed["section_id"] not in sections:
                    reason = (f"row {i} ({parsed['roll_number']}): unknown section "
                              f"{parsed['section_id']} (import sections first)")
                elif parsed["session_id"] not in sessions:
                    reason = (f"row {i} ({parsed['roll_number']}): unknown session "
                              f"{parsed['session_id']} (import sessions first)")
                if reason:
                    bad.append(reason)
                    self.stdout.write(f"REJECT {reason}")
                    continue
                student = Student.objects.filter(roll_number=parsed["roll_number"]).first()
                if not opts["allow_clashes"]:
                    found = enrollment_clashes(
                        student, parsed["session_id"],
                        extra_session_codes=planned.get(parsed["roll_number"], set()),
                        department=parsed["department"], semester=parsed["semester"])
                    if found:
                        first = found[0]
                        reason = (f"row {i} ({parsed['roll_number']}): CLASH "
                                  f"{parsed['session_id']} overlaps {first['other']} day "
                                  f"{first['day']} {first['start']}-{first['end']}")
                        bad.append(reason)
                        self.stdout.write(f"REJECT {reason}")
                        continue
                ok.append(parsed)
                planned.setdefault(parsed["roll_number"], set()).add(parsed["session_id"])
                planned_erp[parsed["erp_id"]] = parsed["roll_number"]
                self.stdout.write(f"OK row {i} ({parsed['roll_number']}): {parsed['session_id']} "
                                  f"in {parsed['section_id']}")
            self.stdout.write(f"{len(ok)} ok, {len(bad)} rejected of {len(ok) + len(bad)} rows")
        if not opts["confirm"]:
            return self.stdout.write("dry-run only — zero writes (re-run with --confirm to write)")
        from scheduler.import_batch import begin, finalize, stamp
        written = 0
        with transaction.atomic():
            if (not opts["allow_published"]
                    and TimetableVersion.objects.select_for_update().filter(state="published").exists()):
                raise CommandError("refusing: a published version exists (re-run with --allow-published)")
            batch = begin("enrollments", created_by=opts["actor"])
            for p in ok:
                prior = Student.objects.filter(roll_number=p["roll_number"]).first()
                # Recheck inside the write transaction: the preview/dry-run may
                # be minutes old, and another enrollment can land between it
                # and Confirm. Reject before changing any Student fields.
                if not opts["allow_clashes"]:
                    found = enrollment_clashes(
                        prior, p["session_id"], department=p["department"],
                        semester=p["semester"])
                    if found:
                        first = found[0]
                        reason = (f"row ({p['roll_number']}): CLASH {p['session_id']} "
                                  f"overlaps {first['other']} day {first['day']} "
                                  f"{first['start']}-{first['end']}")
                        bad.append(reason)
                        self.stdout.write(f"REJECT {reason}")
                        continue
                before = None
                if prior is not None:
                    before = {"erp_id": prior.erp_id, "name": prior.name,
                              "department": prior.department, "semester": prior.semester,
                              "year": prior.year, "is_active": prior.is_active}
                defaults = {"name": p["name"], "department": p["department"],
                            "semester": p["semester"], "year": p["year"], "is_active": True}
                defaults["erp_id"] = p["erp_id"]
                student, _ = Student.objects.update_or_create(roll_number=p["roll_number"],
                                                              defaults=defaults)
                stamp(batch, "Student", student.pk, "update" if before else "create", before)
                section = Section.objects.get(code=p["section_id"])
                session = Session.objects.get(code=p["session_id"])
                enr_prior = StudentEnrollment.objects.filter(student=student, section=section,
                                                             session=session).first()
                enr_before = None
                if enr_prior is not None:
                    enr_before = {"is_active": enr_prior.is_active, "grade": enr_prior.grade}
                    StudentEnrollment.objects.filter(pk=enr_prior.pk).update(is_active=True)
                    stamp(batch, "StudentEnrollment", enr_prior.pk, "update", enr_before)
                else:
                    enr = StudentEnrollment.objects.create(student=student, section=section,
                                                           session=session, is_active=True)
                    stamp(batch, "StudentEnrollment", enr.pk, "create")
                written += 1
                AuditLog.objects.create(**audit_entry(actor="import_enrollments", action="import",
                    entity="StudentEnrollment", entity_id=f"{p['roll_number']}:{p['session_id']}",
                    note=f"section={p['section_id']}"))
            finalize(batch, written, len(bad))
        self.stdout.write(self.style.SUCCESS(
            f"wrote {written} enrollments, skipped {len(bad)} rejected "
            f"(batch #{batch.pk})"))
