"""P19 — erp_id report + backfill (identity-only: never a solve input, so NO published-guard by design)."""
import csv
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from scheduler.models import Room, Session
from scheduler.models_audit import AuditLog, audit_entry

HEADER = ["entity", "code", "erp_id"]
TARGETS = (("room", Room), ("session", Session))  # AppUser.erp_id is auth-reserved, out of scope


def _missing(model):
    return [o.code for o in model.objects.order_by("code") if not (o.erp_id or "").strip()]


class Command(BaseCommand):
    help = ("Report missing erp_id (default, zero writes) or backfill from CSV "
            "entity,code,erp_id. erp_id is identity-only, never a solve input, "
            "so no published-guard by design.")

    def add_arguments(self, parser):
        parser.add_argument("mode", nargs="?", default="report", choices=["report", "backfill"])
        parser.add_argument("csv_path", nargs="?")
        parser.add_argument("--confirm", action="store_true", help="write validated rows")

    def handle(self, *args, **opts):
        if opts["mode"] == "report":
            if opts["csv_path"]:
                raise CommandError("report takes no CSV path")
            total = 0
            for entity, model in TARGETS:
                codes = _missing(model)
                for code in codes:
                    self.stdout.write(f"MISSING {entity} {code}")
                self.stdout.write(f"{entity}: {len(codes)} missing erp_id of {model.objects.count()}")
                total += len(codes)
            return self.stdout.write(f"{total} missing erp_id total (report only — zero writes)")
        if not opts["csv_path"]:
            raise CommandError("backfill needs a CSV path")
        by_entity = dict(TARGETS)
        with open(opts["csv_path"], newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != HEADER:
                raise CommandError(f"bad header {reader.fieldnames} (want {HEADER})")
            ok, bad, seen = [], [], set()
            for i, row in enumerate(reader, start=2):
                entity = (row.get("entity") or "").strip()
                code = (row.get("code") or "").strip()
                erp = (row.get("erp_id") or "").strip()
                if entity not in by_entity:
                    reason = f"row {i} ({code or '?'}): bad entity {entity!r} (room/session only)"
                elif (entity, code) in seen:
                    reason = f"row {i} ({code}): duplicate row for {entity} (first wins)"
                elif not erp:
                    reason = f"row {i} ({code}): blank erp_id (never clears)"
                elif not by_entity[entity].objects.filter(code=code).exists():
                    reason = f"row {i} ({code}): unknown {entity} code"
                else:
                    reason = ""
                if reason:
                    bad.append(reason)
                    self.stdout.write(f"REJECT {reason}")
                else:
                    seen.add((entity, code))
                    ok.append((entity, code, erp))
                    self.stdout.write(f"{'WOULD-SET' if not opts['confirm'] else 'OK'} {entity} {code} -> {erp}")
            self.stdout.write(f"{len(ok)} ok, {len(bad)} rejected of {len(ok) + len(bad)} rows")
        if not opts["confirm"]:
            return self.stdout.write("dry-run only — zero writes (re-run with --confirm to write)")
        for entity, code, erp in ok:
            with transaction.atomic():
                by_entity[entity].objects.filter(code=code).update(erp_id=erp)
                AuditLog.objects.create(**audit_entry(actor="erp_backfill", action="backfill",
                    entity=entity.capitalize(), entity_id=code, note=f"erp_id={erp}"))
        self.stdout.write(self.style.SUCCESS(f"wrote {len(ok)} erp_ids, skipped {len(bad)} rejected"))
