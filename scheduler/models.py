"""A1 S2 — core tables mirroring frozen contracts. No solver imports."""
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

ROOM_TYPES = (("theory", "Theory"), ("lab", "Lab"))
CR_STATUS = (("pending", "Pending"), ("approved", "Approved"), ("rejected", "Rejected"))


class Room(models.Model):
    code = models.CharField(max_length=32, unique=True)
    erp_id = models.CharField(max_length=64, null=True, blank=True)
    capacity = models.PositiveIntegerField()
    type = models.CharField(max_length=10, choices=ROOM_TYPES)
    home_dept = models.CharField(max_length=32)

    class Meta:
        indexes = [
            models.Index(fields=("home_dept",), name="room_home_dept_idx"),
        ]

    def __str__(self) -> str:
        return self.code


class Session(models.Model):
    code = models.CharField(max_length=32, unique=True)
    erp_id = models.CharField(max_length=64, null=True, blank=True)
    course = models.CharField(max_length=128)
    duration_min = models.PositiveIntegerField(validators=[MinValueValidator(60), MaxValueValidator(180)])
    is_merged = models.BooleanField(default=False)
    section_ids = models.JSONField(default=list)
    combined_strength = models.PositiveIntegerField()
    # Solver additive-optional proposal fields (S3/S4): null => no constraint.
    required_room_type = models.CharField(max_length=10, choices=ROOM_TYPES, null=True, blank=True)
    windows_group = models.CharField(max_length=32, null=True, blank=True)
    # Owning teacher (name, matches AppUser for teachers): null => teacher-overlap rule cannot fire.
    teacher = models.CharField(max_length=128, null=True, blank=True)

    def __str__(self) -> str:
        return self.code


class ChangeRequest(models.Model):
    teacher = models.CharField(max_length=128)
    # Proposed fields stay optional end-to-end (frozen contract allows nulls);
    # a request names only what the teacher actually proposes.
    proposed_day = models.PositiveSmallIntegerField(null=True, blank=True)
    proposed_start = models.CharField(max_length=5, null=True, blank=True)
    proposed_duration = models.PositiveIntegerField(null=True, blank=True)
    proposed_room = models.CharField(max_length=32, null=True, blank=True)
    reason = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=CR_STATUS, default="pending")

    class Meta:
        indexes = [
            models.Index(fields=("status",), name="changerequest_status_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.teacher}:{self.proposed_day}:{self.proposed_start}"


# A0 unblock: Django only auto-imports `<app>.models`, so every sibling model module
# was invisible to the app registry — no tables, no migrations, and the admin
# registrations pointed at models that did not exist. Importing them here is the
# conventional single-app models-package pattern and changes no field.
from .models_assignments import Assignment  # noqa: E402,F401
from .models_audit import AuditLog  # noqa: E402,F401
from .models_section import Section  # noqa: E402,F401
from .models_version import AppUser, TimetableVersion  # noqa: E402,F401
from .models_windows import RoomWindow  # noqa: E402,F401
