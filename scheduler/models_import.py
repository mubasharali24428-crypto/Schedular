"""Phase 4 — import batches (4.3 undo) + column-mapping templates (4.2).

Every import (CLI or web) writes one ImportBatch row and stamps each entity it
wrote into `rows` as `{"model": ..., "pk": ..., "action": "create"|"update",
"before": {...}}`. `before` holds the prior field values of an update, so
`import_batch.undo_batch` can roll a whole import back without a dump: updates
are restored in place, rows the batch created are deleted — but only while
nothing else references them (archive-never-delete: a room in use, a section
with enrollments, a session with published placements is kept and reported).
"""
from django.db import models
from django.utils import timezone


class ImportBatch(models.Model):
    kind = models.CharField(max_length=32)  # rooms/sessions/teachers/sections/enrollments
    created_by = models.CharField(max_length=128, default="cli")
    created_at = models.DateTimeField(default=timezone.now)
    written = models.PositiveIntegerField(default=0)
    rejected = models.PositiveIntegerField(default=0)
    rows = models.JSONField(default=list)
    undone = models.BooleanField(default=False)
    undone_at = models.DateTimeField(null=True, blank=True)
    undone_by = models.CharField(max_length=128, blank=True, default="")

    class Meta:
        ordering = ("-pk",)

    def __str__(self) -> str:
        return f"#{self.pk} {self.kind} by {self.created_by}: {self.written} written"


class ImportTemplate(models.Model):
    """A saved column mapping for one import kind: {HEADER field: uploaded column}."""

    kind = models.CharField(max_length=32)
    name = models.CharField(max_length=64)
    mapping = models.JSONField()
    created_by = models.CharField(max_length=128, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("kind", "name"), name="unique_import_template_name"),
        ]
        ordering = ("kind", "name")

    def __str__(self) -> str:
        return f"{self.kind}:{self.name}"
