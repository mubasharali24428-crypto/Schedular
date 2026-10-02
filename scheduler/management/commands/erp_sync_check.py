"""P52 — erp_id sync checker (report only, zero writes; writes stay in erp_backfill)."""
import csv
from django.core.management.base import BaseCommand, CommandError
from scheduler.models import Room, Session

HEADER = ["entity", "code", "erp_id"]
TARGETS = (("room", Room), ("session", Session))  # AppUser.erp_id is auth-reserved, out of scope


class Command(BaseCommand):
    help = ("Compare DB erp_ids against an ERP export CSV (entity,code,erp_id). "
            "Report only — zero writes, always; --confirm is refused, "
            "writes stay in erp_backfill.")

    def add_arguments(self, parser):
        parser.add_argument("csv_path")
        parser.add_argument("--confirm", action="store_true",
                            help="REFUSED: checker never writes (use erp_backfill to write)")

    def handle(self, *args, **opts):
        if opts["confirm"]:
            return self.stdout.write("REFUSED --confirm: erp_sync_check never writes "
                                     "(use erp_backfill to write)")
        by_entity = dict(TARGETS)
        with open(opts["csv_path"], newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != HEADER:
                raise CommandError(f"bad header {reader.fieldnames} (want {HEADER})")
            erp, seen = {}, set()
            for i, row in enumerate(reader, start=2):
                entity = (row.get("entity") or "").strip()
                code = (row.get("code") or "").strip()
                if entity not in by_entity:
                    self.stdout.write(f"REJECT row {i} ({code or '?'}): bad entity {entity!r} (room/session only)")
                elif (entity, code) in seen:
                    self.stdout.write(f"REJECT row {i} ({code}): duplicate row for {entity} (first wins)")
                else:
                    seen.add((entity, code))
                    erp[(entity, code)] = (row.get("erp_id") or "").strip()
        missing = mismatched = orphaned = 0
        for entity, model in TARGETS:
            for o in model.objects.order_by("code"):
                db = (o.erp_id or "").strip()
                if not db:
                    self.stdout.write(f"MISSING {entity} {o.code}")
                    missing += 1
                elif (entity, o.code) in erp and erp[(entity, o.code)] != db:
                    self.stdout.write(f"MISMATCH {entity} {o.code}: db {db!r} != erp {erp[(entity, o.code)]!r}")
                    mismatched += 1
        for entity, code in sorted(erp):
            if not by_entity[entity].objects.filter(code=code).exists():
                self.stdout.write(f"ORPHAN {entity} {code} (in ERP export, no DB row)")
                orphaned += 1
        self.stdout.write(f"{missing} missing, {mismatched} mismatched, {orphaned} orphaned "
                          "(report only — zero writes)")
