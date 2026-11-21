"""Phase 4.1 — bulk CSV teacher import (default dry-run: report only, zero writes).

A teacher row creates/updates the auth user (username = teacher_id, unusable
password until an admin sets one) plus its AppUser profile with role "teacher".
Undo (4.3) deletes both via the profile row's user_id.
"""
import csv
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from scheduler.models_audit import AuditLog, audit_entry
from scheduler.models_import import ImportBatch  # noqa: F401 — undo path import consistency
from scheduler.models_version import AppUser
from scheduler.models_version import TimetableVersion

HEADER = ["teacher_id", "name", "department", "email"]


def validate_row(row, n):
    """CSV dict -> (parsed, '') or (None, reason); first failure wins."""
    tid = (row.get("teacher_id") or "").strip()
    if not tid:
        return None, f"row {n} (?): teacher_id must be non-empty"
    if len(tid) > 150:
        return None, f"row {n} ({tid[:20]}…): teacher_id exceeds 150 characters"
    name = (row.get("name") or "").strip()
    if not name:
        return None, f"row {n} ({tid}): name must be non-empty"
    if len(name) > 128:
        return None, f"row {n} ({tid}): name exceeds 128 characters"
    dept = (row.get("department") or "").strip()
    if not dept:
        return None, f"row {n} ({tid}): department must be non-empty"
    if len(dept) > 64:
        return None, f"row {n} ({tid}): department exceeds 64 characters"
    email = (row.get("email") or "").strip()
    if len(email) > 254 or (email and "@" not in email):
        return None, f"row {n} ({tid}): bad email {email!r}"
    return {"teacher_id": tid, "name": name, "department": dept, "email": email}, ""


class Command(BaseCommand):
    help = "Bulk import teachers (auth user + profile) from CSV (default dry-run: report only, zero writes)."

    def add_arguments(self, parser):
        parser.add_argument("csv_path")
        parser.add_argument("--confirm", action="store_true", help="write validated rows")
        parser.add_argument("--allow-published", action="store_true")
        parser.add_argument("--actor", default="cli")

    def handle(self, *args, **opts):
        self.stdout.write("BACKUP REMINDER: dump the DB first, e.g. sqlite3 db.sqlite3 .dump > teachers_backup.sql")
        users = get_user_model()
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
                    self.stdout.write(f"OK row {i} ({parsed['teacher_id']}): {parsed['name']} [{parsed['department']}]")
            self.stdout.write(f"{len(ok)} ok, {len(bad)} rejected of {len(ok) + len(bad)} rows")
        if not opts["confirm"]:
            return self.stdout.write("dry-run only — zero writes (re-run with --confirm to write)")
        from scheduler.import_batch import begin, finalize, stamp
        with transaction.atomic():
            if (not opts["allow_published"]
                    and TimetableVersion.objects.select_for_update().filter(state="published").exists()):
                raise CommandError("refusing: a published version exists (re-run with --allow-published)")
            batch = begin("teachers", created_by=opts["actor"])
            for p in ok:
                prior = AppUser.objects.select_related("user").filter(user__username=p["teacher_id"]).first()
                profile_before = None
                if prior is not None:
                    profile_before = {"name": prior.name, "role": prior.role,
                                      "department": prior.department}
                user = users.objects.filter(username=p["teacher_id"]).first()
                user_before = None
                if user is None:
                    user = users.objects.create(username=p["teacher_id"],
                                                first_name=p["name"], email=p["email"])
                    user.set_unusable_password()
                    user.save()
                    stamp(batch, "User", user.pk, "create")
                else:
                    user_before = {"first_name": user.first_name, "email": user.email}
                    user.first_name, user.email = p["name"], p["email"]
                    user.save(update_fields=["first_name", "email"])
                    stamp(batch, "User", user.pk, "update", user_before)
                profile = AppUser.objects.update_or_create(user=user, defaults={
                    "name": p["name"], "role": "teacher", "department": p["department"]})[0]
                stamp(batch, "AppUser", profile.pk,
                      "update" if profile_before else "create", profile_before)
                AuditLog.objects.create(**audit_entry(actor="import_teachers", action="import",
                    entity="AppUser", entity_id=p["teacher_id"],
                    note=f"name={p['name']} dept={p['department']} email={p['email'] or '—'}"))
            finalize(batch, len(ok), len(bad))
        self.stdout.write(self.style.SUCCESS(f"wrote {len(ok)} teachers, skipped {len(bad)} rejected (batch #{batch.pk})"))
