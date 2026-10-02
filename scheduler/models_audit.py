"""A1 S9 — audit log (who changed what; ERP reads published only later)."""
from django.db import models


class AuditLog(models.Model):
    actor = models.CharField(max_length=128)
    action = models.CharField(max_length=32)
    entity = models.CharField(max_length=64)
    entity_id = models.CharField(max_length=64)
    at = models.DateTimeField(auto_now_add=True)
    note = models.TextField(blank=True)
    # FaceScope audit_service parity: who and from where (proxy-aware IP).
    ip_address = models.CharField(max_length=45, blank=True, default="")

    class Meta:
        indexes = [
            models.Index(fields=("entity", "-at"), name="auditlog_entity_at_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.at}:{self.actor}:{self.action}:{self.entity}"


def audit_entry(actor: str, action: str, entity: str, entity_id: str, note: str = "") -> dict:
    return {"actor": actor, "action": action, "entity": entity, "entity_id": entity_id, "note": note}
