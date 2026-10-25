"""Phase 4.8 — anchor the audit chain's head hash outside the database.

The hash chain (A1 S9) detects edits and mid-chain deletions; its documented
blind spot is truncating the NEWEST rows. This command closes it: on a schedule
(cron), it appends the current head hash to an append-only file outside the DB.
`--check` proves the anchored hash still exists in the (verified) chain — a
truncation that removes it fails loudly, which is the cron alert.
"""
import json
import os
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from scheduler.models_audit import AuditLog, audit_entry, verify_chain


def anchor_path() -> Path:
    configured = getattr(settings, "SCHED_AUDIT_ANCHOR_PATH", "") or ""
    if configured:
        return Path(configured)
    return Path(settings.BASE_DIR) / "var" / "audit_anchor.jsonl"


def head() -> tuple[int, str]:
    row = AuditLog.objects.order_by("-pk").values_list("pk", "row_hash").first()
    if row is None:
        raise CommandError("no audit rows exist yet — nothing to anchor")
    return row


class Command(BaseCommand):
    help = ("Append the audit chain's head hash to the external anchor file "
            "(schedule via cron). --check verifies the last anchor still exists "
            "in a verified chain; non-zero exit on failure = the alert.")

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true",
                            help="verify the last anchor against the live chain")
        parser.add_argument("--print", action="store_true",
                            help="print the head hash only (pipe to an external store)")

    def handle(self, *args, **opts):
        pk, row_hash = head()
        if opts["print"]:
            broken = verify_chain()
            if broken:
                raise CommandError(f"chain is broken at row {broken[0]} ({broken[1]}) — "
                                   "not exporting a tampered head")
            self.stdout.write(row_hash)
            return
        if opts["check"]:
            self._check(pk, row_hash)
            return
        broken = verify_chain()
        if broken:
            raise CommandError(f"chain is broken at row {broken[0]} ({broken[1]}) — "
                               "not anchoring a tampered chain")
        path = anchor_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"at": datetime.now(dt_timezone.utc).isoformat(),
                 "head_hash": row_hash, "head_pk": pk}
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        AuditLog.objects.create(**audit_entry(actor="anchor_audit", action="anchor",
                                              entity="AuditLog", entity_id=str(pk),
                                              note=f"head {row_hash[:12]}… anchored to {path.name}"))
        self.stdout.write(self.style.SUCCESS(
            f"anchored head {row_hash[:12]}… (row {pk}) to {path}"))

    def _check(self, latest_pk, latest_hash):
        path = anchor_path()
        if not path.exists():
            raise CommandError(f"no anchor file at {path} — run anchor_audit first")
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not lines:
            raise CommandError(f"anchor file {path} is empty — run anchor_audit first")
        try:
            anchor = json.loads(lines[-1])
        except json.JSONDecodeError:
            raise CommandError(f"last line of {path} is not valid JSON (file tampered?)") from None
        anchored = anchor.get("head_hash", "")
        anchored_pk = anchor.get("head_pk")
        if (not isinstance(anchored, str) or len(anchored) != 64
                or not isinstance(anchored_pk, int) or anchored_pk < 1):
            raise CommandError(f"last line of {path} has an invalid anchor shape (file tampered?)")
        broken = verify_chain()
        if broken:
            raise CommandError(f"chain is broken at row {broken[0]} ({broken[1]})")
        if not AuditLog.objects.filter(row_hash=anchored).exists():
            raise CommandError(f"anchored hash {anchored[:12]}… no longer in the chain — "
                               "rows were truncated after the last anchor")
        since = AuditLog.objects.filter(pk__gt=anchored_pk).count()
        if anchored == latest_hash:
            self.stdout.write(self.style.SUCCESS(
                f"OK: head {latest_hash[:12]}… still the anchored hash (chain verified)"))
        else:
            self.stdout.write(self.style.SUCCESS(
                f"OK: anchor {anchored[:12]}… still present, {since} newer row(s); "
                "re-anchor to extend coverage"))
