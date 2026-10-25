"""Phase 4 — ERP drift rows (4.4).

`erp_sync_check --record` (the scheduled scan) persists each finding it reports,
so drift becomes a work queue instead of a log line: one open row per
(entity, code, kind). A later scan that no longer finds it closes the row;
the drift page's resolve actions (take the ERP value / ignore) close it too.
Findings are computed against live DB state, so the row is a pointer, not a
copy — `db_value`/`erp_value` are what the scan saw, for the "ERP says X / we
say Y" display.
"""
from django.db import models
from django.utils import timezone

DRIFT_KINDS = (("missing", "missing"), ("mismatch", "mismatch"), ("orphan", "orphan"))
DRIFT_STATUSES = (("open", "open"), ("resolved", "resolved"), ("ignored", "ignored"))


class ErpDrift(models.Model):
    entity = models.CharField(max_length=16)  # room/session (erp_sync_check TARGETS)
    code = models.CharField(max_length=32)
    kind = models.CharField(max_length=16, choices=DRIFT_KINDS)
    db_value = models.CharField(max_length=64, blank=True, default="")
    erp_value = models.CharField(max_length=64, blank=True, default="")
    status = models.CharField(max_length=16, choices=DRIFT_STATUSES, default="open")
    detected_at = models.DateTimeField(default=timezone.now)
    resolved_at = models.DateTimeField(null=True, blank=True)
    resolved_by = models.CharField(max_length=128, blank=True, default="")
    resolution = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("entity", "code", "kind"),
                                    condition=models.Q(status="open"),
                                    name="unique_open_erp_drift"),
        ]
        indexes = [models.Index(fields=("status",), name="erpdrift_status_idx")]
        ordering = ("entity", "code")

    def __str__(self) -> str:
        return f"{self.entity}:{self.code} {self.kind} ({self.status})"
