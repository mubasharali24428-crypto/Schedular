"""A1 S9 — audit log (who changed what; ERP reads published only later).

R4.1: tamper-evident. Rows are append-only through the ORM and hash-chained: each row stores the
previous row's hash and its own (sha256 over its fields), so editing a row, or deleting one from
the middle, breaks the chain and `manage.py verify_audit` names the first bad row. Only
`purge_audit` (retention) may delete, via `AuditLog.objects.for_retention()`.

Limits, stated plainly: this detects tampering by someone with database access, it cannot
prevent it (they can rewrite the whole chain); truncating the newest rows is not detectable
without an external anchor; rows written before 0021 carry no hash and are skipped.
"""
import hashlib
from datetime import timezone as dt_timezone

from django.db import models, transaction
from django.utils import timezone


class AuditImmutable(Exception):
    """An audit row may not be edited or deleted through the ORM."""


class AuditQuerySet(models.QuerySet):
    _retention = False

    def _clone(self):
        clone = super()._clone()
        clone._retention = self._retention
        return clone

    def for_retention(self):
        """The one door to deletion/updates: retention and (test) cleanup, never request code."""
        clone = self._clone()
        clone._retention = True
        return clone

    def _guard(self):
        if not self._retention:
            raise AuditImmutable("audit rows are append-only; use for_retention() for retention")

    def update(self, **kwargs):
        self._guard()
        return super().update(**kwargs)

    def delete(self):
        self._guard()
        return super().delete()

    def bulk_create(self, *args, **kwargs):
        raise AuditImmutable("bulk_create would skip the hash chain; create rows one at a time")

    def bulk_update(self, *args, **kwargs):
        raise AuditImmutable("audit rows are append-only")


class AuditLog(models.Model):
    actor = models.CharField(max_length=128)
    action = models.CharField(max_length=32)
    entity = models.CharField(max_length=64)
    entity_id = models.CharField(max_length=64)
    at = models.DateTimeField(default=timezone.now, editable=False)
    note = models.TextField(blank=True)
    # FaceScope audit_service parity: who and from where (proxy-aware IP).
    ip_address = models.CharField(max_length=45, blank=True, default="")
    # Joins this row to its access-log line (scheduler.logfields.request_id).
    request_id = models.CharField(max_length=64, blank=True, default="")
    prev_hash = models.CharField(max_length=64, blank=True, default="")
    row_hash = models.CharField(max_length=64, blank=True, default="")

    objects = AuditQuerySet.as_manager()

    class Meta:
        indexes = [
            models.Index(fields=("entity", "-at"), name="auditlog_entity_at_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.at}:{self.actor}:{self.action}:{self.entity}"

    def compute_hash(self) -> str:
        parts = (
            self.prev_hash, self.actor, self.action, self.entity, self.entity_id,
            self.at.astimezone(dt_timezone.utc).isoformat(), self.note, self.ip_address, self.request_id,
        )
        return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AuditImmutable("audit rows are append-only")
        # Serialised with other writers by SQLite's IMMEDIATE transactions (settings), so two
        # workers cannot both chain onto the same previous row.
        with transaction.atomic():
            self.prev_hash = (
                type(self).objects.order_by("-pk").values_list("row_hash", flat=True).first() or "")
            self.row_hash = self.compute_hash()
            super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AuditImmutable("audit rows are append-only")


def verify_chain():
    """`None` when the chain holds, else `(row_id, reason)` for the first bad row."""
    previous = None
    for row in AuditLog.objects.order_by("pk").iterator():
        if not row.row_hash:
            if previous is not None:
                return row.pk, "hash missing"
            continue  # unhashed rows from before 0021
        if row.compute_hash() != row.row_hash:
            return row.pk, "row content does not match its hash (edited)"
        if previous is not None and row.prev_hash != previous.row_hash:
            return row.pk, "chain broken before this row (a row was removed or reordered)"
        previous = row
    return None


def audit_entry(actor: str, action: str, entity: str, entity_id: str, note: str = "") -> dict:
    return {"actor": actor, "action": action, "entity": entity, "entity_id": entity_id, "note": note}
