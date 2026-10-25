"""P52 — erp_id sync checker (report only, zero writes; writes stay in erp_backfill).

4.4: `--record` (the scheduled mode) turns each finding into an open ErpDrift
row — one per (entity, code, kind) — and closes open rows the scan no longer
finds, so drift becomes a resolvable queue instead of a log line.
"""
import csv
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from scheduler.models import Room, Session

HEADER = ["entity", "code", "erp_id"]
TARGETS = (("room", Room), ("session", Session))  # AppUser.erp_id is auth-reserved, out of scope


class Command(BaseCommand):
    help = ("Compare DB erp_ids against an ERP export CSV (entity,code,erp_id). "
            "Report only — zero writes, always; --confirm is refused, "
            "writes stay in erp_backfill. --record opens/resolves ErpDrift rows "
            "so the drift page can resolve them.")

    def add_arguments(self, parser):
        parser.add_argument("csv_path")
        parser.add_argument("--confirm", action="store_true",
                            help="REFUSED: checker never writes erp_ids (use erp_backfill)")
        parser.add_argument("--record", action="store_true",
                            help="persist findings as ErpDrift rows (4.4 scheduled mode)")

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
        findings = []  # (entity, code, kind, db_value, erp_value)
        for entity, model in TARGETS:
            for o in model.objects.order_by("code"):
                db = (o.erp_id or "").strip()
                if not db:
                    self.stdout.write(f"MISSING {entity} {o.code}")
                    missing += 1
                    # If ERP does carry the row, retain its value so "Take ERP
                    # value" can actually repair the missing local id.
                    findings.append((entity, o.code, "missing", "",
                                     erp.get((entity, o.code), "")))
                elif (entity, o.code) in erp and erp[(entity, o.code)] != db:
                    self.stdout.write(f"MISMATCH {entity} {o.code}: db {db!r} != erp {erp[(entity, o.code)]!r}")
                    mismatched += 1
                    findings.append((entity, o.code, "mismatch", db, erp[(entity, o.code)]))
        for entity, code in sorted(erp):
            if not by_entity[entity].objects.filter(code=code).exists():
                self.stdout.write(f"ORPHAN {entity} {code} (in ERP export, no DB row)")
                orphaned += 1
                findings.append((entity, code, "orphan", "", erp[(entity, code)]))
        self.stdout.write(f"{missing} missing, {mismatched} mismatched, {orphaned} orphaned "
                          "(report only — zero writes)")
        if opts["record"]:
            self._record(findings)

    def _record(self, findings):
        from django.utils import timezone as tz
        from scheduler.models_erp import ErpDrift
        from scheduler.models_audit import AuditLog, audit_entry
        seen = set()
        opened = cleared = 0
        with transaction.atomic():
            for entity, code, kind, db_value, erp_value in findings:
                seen.add((entity, code, kind))
                _, created = ErpDrift.objects.update_or_create(
                    entity=entity, code=code, kind=kind, status="open",
                    defaults={"db_value": db_value, "erp_value": erp_value})
                if created:
                    opened += 1
            for drift in ErpDrift.objects.select_for_update().filter(status="open"):
                if (drift.entity, drift.code, drift.kind) not in seen:
                    drift.status, drift.resolution = "resolved", "cleared on rescan"
                    drift.resolved_at = tz.now()
                    drift.resolved_by = "erp_sync_check"
                    drift.save(update_fields=["status", "resolution", "resolved_at", "resolved_by"])
                    cleared += 1
            AuditLog.objects.create(**audit_entry(
                actor="erp_sync_check", action="erp_drift_scan", entity="ErpDrift",
                entity_id="scan", note=f"{len(findings)} findings ({opened} new open rows), "
                f"{cleared} cleared by rescan"))
        self.stdout.write(f"recorded: {opened} new drift row(s), {cleared} cleared on rescan")
