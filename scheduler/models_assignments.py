"""Persisted solver output (S11 backlog item: assignments were never stored).

The solver returns `{assignments[], conflicts[], score}` as pure dicts; until now
nothing wrote them back, so a saved published version had zero rows and only a
live solve could produce an export. Assignment stores one row per placed block
(a split session stores one row per part), so CSV/ICS/PDF export read the saved
version instead of re-solving the current DB state — an archived version therefore
exports exactly what was published, not what the data happens to look like today.

DisruptionEvent (P35): persistent log of each disruption repair applied to a
TimetableVersion. One row per event kind in the repair plan.
"""
from contextlib import contextmanager
from datetime import timedelta

from django.db import models, router, transaction
from django.utils import timezone

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class DisruptionEvent(models.Model):
    EVENT_TYPES = (
        ("teacher_absent", "Teacher Absent"),
        ("room_closed", "Room Closed"),
        ("teacher_absent_bulk", "Teacher Absent Bulk"),
        ("room_closed_bulk", "Room Closed Bulk"),
        ("extra_class", "Extra Class"),
    )

    version = models.ForeignKey(
        "scheduler.TimetableVersion", on_delete=models.CASCADE, related_name="disruption_events"
    )
    event_type = models.CharField(max_length=32, choices=EVENT_TYPES)
    scope = models.JSONField()  # {"teacher_ids": [...]} | {"room_ids": [...]}
    affected_sessions = models.JSONField()  # list of session_ids
    substitute_map = models.JSONField()  # {"session_id": "teacher_id"}
    created_by = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=("version", "created_at"), name="disruption_version_created_idx"),
        ]
        ordering = ("created_at",)

    def __str__(self) -> str:
        return f"{self.version} {self.event_type} by {self.created_by}"


class PublishedImmutableError(ValueError):
    """Raised when any write path targets Assignment rows of a PUBLISHED version.

    Model-level backstop for D2 (audit): the service layer (store_assignments,
    solve_and_store) already refuses, but services are not the only door — a
    shell session, a management command, a future import can reach the ORM
    directly. The published snapshot is what ERP, exports and students read;
    every write path on the model refuses once its version is published."""


class SnapshotVersionConflict(ValueError):
    """A snapshot changed while a writer was preparing its replacement."""


@contextmanager
def locked_assignment_versions(version_ids, using):
    """Serialize snapshot writes with publication, checking persisted state."""
    from scheduler.models_version import TimetableVersion

    with transaction.atomic(using=using):
        versions = list(TimetableVersion.objects.using(using).select_for_update()
                        .filter(pk__in=set(version_ids)).order_by("pk"))
        if any(version.state == "published" for version in versions):
            raise PublishedImmutableError("published snapshots are immutable (D2)")
        yield versions


def touch_assignment_versions(version_ids, using, objects=()):
    """Advance the review marker in the same transaction as its snapshot write."""
    from scheduler.models_version import TimetableVersion

    stamps = {}
    for version in (TimetableVersion.objects.using(using).select_for_update()
                    .filter(pk__in=set(version_ids)).order_by("pk")):
        stamp = max(timezone.now(), version.updated_at + timedelta(microseconds=1))
        TimetableVersion.objects.using(using).filter(pk=version.pk).update(updated_at=stamp)
        stamps[version.pk] = stamp
    # Keep explicitly supplied parent objects usable by the next service call.
    for obj in objects:
        version = obj._state.fields_cache.get("version")
        if version is not None and version.pk in stamps:
            version.updated_at = stamps[version.pk]


class AssignmentQuerySet(models.QuerySet):
    """Every bulk path refuses published versions, same as single-row writes."""

    def _version_ids(self):
        return set(self.values_list("version_id", flat=True))

    def _check_sources(self, version_ids):
        if not self._version_ids() <= version_ids:
            raise SnapshotVersionConflict("assignment ownership changed; reload before editing")

    def delete(self):
        with transaction.atomic(using=self.db):
            version_ids = self._version_ids()
            with locked_assignment_versions(version_ids, self.db):
                self._check_sources(version_ids)
                result = super().delete()
                if result[0]:
                    touch_assignment_versions(version_ids, self.db)
                return result

    def bulk_create(self, objs, *args, **kwargs):
        # Materialize once: callers also pass generators and single instances.
        objs = [objs] if isinstance(objs, models.Model) else list(objs)
        version_ids = {obj.version_id for obj in objs if obj.version_id}
        with transaction.atomic(using=self.db):
            # Upserts can overwrite a published row even when the proposed
            # object's destination is a draft. Check existing primary keys too.
            existing = self.model.objects.using(self.db).filter(
                pk__in=[obj.pk for obj in objs if obj.pk is not None])
            version_ids.update(existing.values_list("version_id", flat=True))
            with locked_assignment_versions(version_ids, self.db):
                existing._check_sources(version_ids)
                result = super().bulk_create(objs, *args, **kwargs)
                if result:
                    touch_assignment_versions(version_ids, self.db, objs)
                return result

    def update(self, **kwargs):
        with transaction.atomic(using=self.db):
            source_ids = self._version_ids()
            version_ids = set(source_ids)
            target = kwargs.get("version_id", kwargs.get("version"))
            if hasattr(target, "resolve_expression"):
                # bulk_update builds CASE expressions; evaluate their destinations
                # as well as the currently stored parents before allowing a move.
                version_ids.update(self.annotate(_target_version=target)
                                   .values_list("_target_version", flat=True))
            elif target is not None:
                version_ids.add(getattr(target, "pk", target))
            with locked_assignment_versions(version_ids, self.db):
                self._check_sources(source_ids)
                if hasattr(target, "resolve_expression"):
                    targets = set(self.annotate(_target_version=target)
                                  .values_list("_target_version", flat=True))
                    if not targets <= version_ids:
                        raise SnapshotVersionConflict("assignment destination changed; reload before editing")
                result = super().update(**kwargs)
                if result:
                    touch_assignment_versions(version_ids, self.db)
                return result

    def bulk_update(self, objs, fields, batch_size=None):
        # Django uses an inner atomic(savepoint=False). Keep a refusal from
        # poisoning an enclosing request transaction when the caller handles it.
        with transaction.atomic(using=self.db):
            return super().bulk_update(objs, fields, batch_size=batch_size)


class AssignmentManager(models.Manager.from_queryset(AssignmentQuerySet)):
    pass


class Assignment(models.Model):
    objects = AssignmentManager()

    version = models.ForeignKey("scheduler.TimetableVersion", on_delete=models.CASCADE, related_name="assignments")
    session_id = models.CharField(max_length=32)  # Session.code at publish time
    day = models.PositiveSmallIntegerField()  # 0=Mon..6=Sun, same grid as solver
    start = models.CharField(max_length=5)  # HH:MM
    end = models.CharField(max_length=5)  # HH:MM
    room_id = models.CharField(max_length=32)  # Room.code at publish time
    part_index = models.PositiveSmallIntegerField(null=True, blank=True)  # split blocks only
    substitute_teacher = models.CharField(max_length=128, null=True, blank=True)  # D1 phase 2: P34 writes substitutes

    class Meta:
        constraints = [
            # One block per (version, session, day, start, room): a re-publish
            # replaces rows instead of stacking duplicates on top of old ones.
            models.UniqueConstraint(
                fields=("version", "session_id", "day", "start", "room_id"),
                name="unique_assignment_per_version",
            )
        ]
        ordering = ("day", "start", "room_id", "session_id")

    def _stored_version_ids(self, using):
        return set(type(self)._base_manager.using(using).filter(pk=self.pk)
                   .values_list("version_id", flat=True)) if self.pk is not None else set()

    def save(self, *args, **kwargs):
        using = kwargs.get("using") or router.db_for_write(type(self), instance=self)
        with transaction.atomic(using=using):
            version_ids = self._stored_version_ids(using) | {self.version_id}
            with locked_assignment_versions(version_ids, using):
                if not self._stored_version_ids(using) <= version_ids:
                    raise SnapshotVersionConflict("assignment ownership changed; reload before editing")
                result = super().save(*args, **kwargs)
                touch_assignment_versions(version_ids, using, [self])
                return result

    def delete(self, *args, **kwargs):
        using = kwargs.get("using") or router.db_for_write(type(self), instance=self)
        with transaction.atomic(using=using):
            version_ids = self._stored_version_ids(using)
            with locked_assignment_versions(version_ids, using):
                if not self._stored_version_ids(using) <= version_ids:
                    raise SnapshotVersionConflict("assignment ownership changed; reload before editing")
                result = super().delete(*args, **kwargs)
                if result[0]:
                    touch_assignment_versions(version_ids, using, [self])
                return result

    def day_name(self) -> str:
        return DAY_NAMES[self.day] if 0 <= self.day <= 6 else str(self.day)

    def __str__(self) -> str:
        return f"{self.session_id} {self.day_name()} {self.start}-{self.end} @ {self.room_id}"
