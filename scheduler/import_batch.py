"""Phase 4.3 — every import stamps an ImportBatch; undo rolls a whole batch back.

Writes go through `stamp()`, which records what an import did per entity:
`update` rows keep their prior field values in `before`, `create` rows are
marked for deletion. Undo (reverse row order) restores updates in place and
deletes created rows — EXCEPT rows something else now depends on: a room with
assignments/windows, a session with placements or enrollments, a section with
enrollments, a student with enrollments are KEPT and reported, never deleted
(archive-never-delete). While a published version exists, undo refuses the way
the import commands themselves do.
"""
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from scheduler.models import Room, Session, Student, StudentEnrollment
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog, audit_entry
from scheduler.models_import import ImportBatch
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion

_MODELS = {"Room": Room, "Session": Session, "Section": Section, "Student": Student,
           "StudentEnrollment": StudentEnrollment,
           "AppUser": AppUser, "User": get_user_model()}

# Per-model "in use" guards: a created row the batch may NOT delete on undo.
# Everything unguarded (AppUser, User) is deletable when a batch created it.
_IN_USE = {
    "Room": lambda obj: (Assignment.objects.filter(room_id=obj.code).exists()
                         or obj.window_rows.exists()),
    "Session": lambda obj: (Assignment.objects.filter(session_id=obj.code).exists()
                            or obj.enrollments.exists()),
    "Section": lambda obj: obj.enrollments.exists(),
    "Student": lambda obj: obj.enrollments.exists(),
}


def begin(kind: str, created_by: str = "cli") -> ImportBatch:
    return ImportBatch.objects.create(kind=kind, created_by=created_by)


def stamp(batch: ImportBatch, model: str, pk: int, action: str, before: dict | None = None) -> None:
    """Record one written entity on the batch; `before` enables update-revert."""
    batch.rows.append({"model": model, "pk": pk, "action": action, "before": before or {}})


def finalize(batch: ImportBatch, written: int, rejected: int) -> ImportBatch:
    batch.written, batch.rejected = written, rejected
    batch.save(update_fields=["written", "rejected", "rows"])
    return batch


def _restore_windows(room: Room, before: list) -> None:
    room.window_rows.all().delete()
    window_model = room.window_rows.model
    window_model.objects.bulk_create(
        window_model(room=room, days=list(w["days"]), start=w["start"], end=w["end"],
                     applies_to=w.get("applies_to") or "",
                     is_official=bool(w.get("is_official", False)),
                     source=w.get("source") or "MOCK", department=w.get("department"),
                     semester=w.get("semester"),
                     last_updated_by=w.get("last_updated_by") or "") for w in before)


def undo_batch(batch: ImportBatch, actor: str = "system") -> dict:
    """Roll the batch back. Returns {reverted, kept, gone} — kept names why."""
    reverted = kept = gone = 0
    kept_notes = []
    with transaction.atomic():
        # Refetch under the transaction: two rollback requests must not both
        # act on the same stale `undone=False` object.
        batch = ImportBatch.objects.select_for_update().get(pk=batch.pk)
        if batch.undone:
            raise ValueError(f"batch #{batch.pk} was already undone")
        # Lock the current version set before evaluating the publication guard,
        # so a rollback cannot race an in-flight state transition.
        versions = list(TimetableVersion.objects.select_for_update().all())
        if any(v.state == "published" for v in versions):
            raise ValueError("refusing: a published version exists (archive it first)")
        tracked_users = {row["pk"] for row in batch.rows if row.get("model") == "User"}
        for row in reversed(batch.rows):
            model = _MODELS.get(row["model"])
            if model is None:
                raise ValueError(f"batch #{batch.pk} has unknown model {row['model']!r}")
            if row.get("action") not in ("create", "update"):
                raise ValueError(f"batch #{batch.pk} has unknown action {row.get('action')!r}")
            obj = model._base_manager.filter(pk=row["pk"]).first()
            if obj is None:
                gone += 1  # already deleted by hand — nothing to undo
                continue
            if row["action"] == "update":
                before = dict(row.get("before") or {})
                windows = before.pop("windows", None)
                for field, value in before.items():
                    setattr(obj, field, value)
                obj.save()
                if windows is not None and isinstance(obj, Room):
                    _restore_windows(obj, windows)
                reverted += 1
            else:  # create
                guard = _IN_USE.get(row["model"])
                if guard is not None and guard(obj):
                    kept += 1
                    kept_notes.append(f"{row['model']} {obj}: in use, kept")
                    continue
                if (row["model"] == "AppUser" and obj.user_id
                        and obj.user_id not in tracked_users):
                    # Compatibility for batches written before User rows were
                    # tracked separately. New batches delete the profile here
                    # and process their User row independently in reverse order.
                    _MODELS["User"].objects.filter(pk=obj.user_id).delete()
                else:
                    obj.delete()
                reverted += 1
        batch.undone = True
        batch.undone_at = timezone.now()
        batch.undone_by = actor
        batch.save(update_fields=["undone", "undone_at", "undone_by"])
        note = (f"undid batch #{batch.pk} ({batch.kind}): {reverted} reverted, "
                f"{kept} kept in use, {gone} already gone")
        if kept_notes:
            note += " — " + "; ".join(kept_notes[:5])
        AuditLog.objects.create(**audit_entry(actor=actor, action="import_undo",
                                              entity="ImportBatch", entity_id=str(batch.pk),
                                              note=note))
    return {"reverted": reverted, "kept": kept, "gone": gone}
