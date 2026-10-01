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
from django.db import models

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class DisruptionEvent(models.Model):
    EVENT_TYPES = (
        ("teacher_absent", "Teacher Absent"),
        ("room_closed", "Room Closed"),
        ("teacher_absent_bulk", "Teacher Absent Bulk"),
        ("room_closed_bulk", "Room Closed Bulk"),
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


class Assignment(models.Model):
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

    def day_name(self) -> str:
        return DAY_NAMES[self.day] if 0 <= self.day <= 6 else str(self.day)

    def __str__(self) -> str:
        return f"{self.session_id} {self.day_name()} {self.start}-{self.end} @ {self.room_id}"
