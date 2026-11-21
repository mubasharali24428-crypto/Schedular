"""Phase 5.3 — captured errors, correlated by request_id.

A Sentry-equivalent built on the stack's own rules (no new libraries): a
logging handler writes ERROR+ records to `ErrorEvent`, carrying the
`request_id` the access log and audit chain already use, so a captured error
joins its log line and audit row without any new correlation scheme. The
handler is best-effort by construction — observability must never turn a
served request into a second failure.
"""
from django.db import models
from django.utils import timezone


class ErrorEvent(models.Model):
    at = models.DateTimeField(default=timezone.now)
    logger_name = models.CharField(max_length=128)
    level = models.CharField(max_length=10)
    path = models.CharField(max_length=200, blank=True, default="")
    status = models.PositiveIntegerField(null=True, blank=True)
    request_id = models.CharField(max_length=64, blank=True, default="")
    exc_type = models.CharField(max_length=128, blank=True, default="")
    message = models.TextField(blank=True, default="")

    class Meta:
        ordering = ("-at",)
        indexes = [models.Index(fields=("request_id",), name="errorevent_rid_idx")]

    def __str__(self) -> str:
        return f"{self.at}:{self.exc_type or self.level}:{self.message[:40]}"
