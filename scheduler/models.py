"""A1 S2 — core tables mirroring frozen contracts. No solver imports.

Enhanced with OfficialLabWindow model for official lab schedule support.
"""
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone


# "meeting" is additive (fall-2026 fixture: Library Study Room 3). Solver
# matching only ever looks for "theory"/"lab", so a third choice begs nothing.
ROOM_TYPES = (("theory", "Theory"), ("lab", "Lab"), ("meeting", "Meeting room"))
CR_STATUS = (("pending", "Pending"), ("approved", "Approved"), ("rejected", "Rejected"))


class Room(models.Model):
    code = models.CharField(max_length=32, unique=True)
    # Display name ("Science Building 101"); blank = render the code. Additive:
    # nothing in solver/ or export/ reads it.
    name = models.CharField(max_length=128, blank=True, default="")
    erp_id = models.CharField(max_length=64, null=True, blank=True)
    capacity = models.PositiveIntegerField()
    type = models.CharField(max_length=10, choices=ROOM_TYPES)
    home_dept = models.CharField(max_length=32)
    # Equipment tags ("projector", "whiteboard", ...); display-only fixture data.
    features = models.JSONField(default=list, blank=True)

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
    # Solver S5 additive-optional: owning department, driving the soft
    # home-room preference (solver session key "dept"). Same code space
    # as Room.home_dept (CharField 32) so home_cost's == is string-vs-
    # string; null => no home preference applied.
    dept = models.CharField(max_length=32, null=True, blank=True)
    # P3 (3.7): equipment tags the room must have ("projector", "fume_hood").
    # Hard match in the solver (feature_mismatch) and in validate_draft;
    # absent/empty => no feature constraint. Mirrors Room.features.
    required_features = models.JSONField(default=list, blank=True)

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
    # 2.5 needs an age to remind about. Null on pre-Phase-2 rows: their age is
    # unknown and the reminder sweep skips what it cannot date. reminded_at is
    # the cooldown marker so a daily cron that double-fires cannot double-nag.
    created_at = models.DateTimeField(null=True, blank=True)
    reminded_at = models.DateTimeField(null=True, blank=True)
    # 5.5 analytics: when the decision landed (null while pending; null on
    # legacy rows decided before this column — they report as unknown age).
    decided_at = models.DateTimeField(null=True, blank=True)
    # 6.5 swap requests: a two-party change. kind "swap" rows stay OUT of the
    # admin queue until the named counterpart consents (consent stamped by
    # services.consent_swap); counterpart_consent_at is that stamp.
    kind = models.CharField(max_length=10, default="change")
    counterpart_teacher = models.CharField(max_length=128, blank=True, default="")
    counterpart_consent_at = models.DateTimeField(null=True, blank=True)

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
from .models_recurrence import MeetingException, RecurringMeeting, Term, TermEvent  # noqa: E402,F401
from .models_llm import LLMCredential  # noqa: E402,F401
from .models_ai_conversation import (  # noqa: E402,F401
    Conversation,
    ConversationMessage,
    ToolUsageLog,
    ToolUsageAggregate,
)
from .models_publish import PublishEvent, SolveRun, WebhookDelivery  # noqa: E402,F401
from .models_notify import (  # noqa: E402,F401
    ChangeRequestComment,
    Notification,
    NotificationPreference,
    WebhookEndpoint,
)
from .models_erp import ErpDrift  # noqa: E402,F401
from .models_errors import ErrorEvent  # noqa: E402,F401
from .models_identity import StudentIdentityLink  # noqa: E402,F401
from .models_import import ImportBatch, ImportTemplate  # noqa: E402,F401
from .models_power import TeacherAvailability, TeacherSkill  # noqa: E402,F401
from .models_surface import Blackout, ExamSitting  # noqa: E402,F401
from .models_token import ApiToken, ApiVersionUsage  # noqa: E402,F401
from .models_feed import FeedRevocation  # noqa: E402,F401

# Proposal is declared app_label="scheduler" but lives in the ai package (its
# tool-proposal lane). Without this import it registers only when ai code is
# first imported, so on Postgres the test-runner flush's single TRUNCATE
# statement misses scheduler_proposal and fails its FK check — the same
# lazy-registration trap models_token fell into.
from ai.proposal_manager import Proposal  # noqa: E402,F401

# =============================================================================
# STUDENT ERP INTEGRATION MODELS (Phase 2 Enhancement)
# =============================================================================
class Student(models.Model):
    """Student record for ERP integration and timetable access."""
    
    # Identity
    erp_id = models.CharField(max_length=64, unique=True)  # ERP student ID
    roll_number = models.CharField(max_length=32, unique=True)  # Roll number
    name = models.CharField(max_length=128)
    email = models.EmailField(max_length=254, blank=True)
    
    # Academic info
    department = models.CharField(max_length=32)  # Department code
    semester = models.CharField(max_length=16)  # "Fall 2024", "Spring 2025"
    year = models.PositiveSmallIntegerField()  # 1, 2, 3, 4 (year of study)
    program = models.CharField(max_length=64, blank=True)  # "B.Tech", "M.Tech", "PhD"
    
    # Enrollment
    section_ids = models.JSONField(default=list)  # Sections student is enrolled in
    is_active = models.BooleanField(default=True)
    
    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        indexes = [
            models.Index(fields=["department", "semester"]),
            models.Index(fields=["is_active"]),
            models.Index(fields=["roll_number"]),
        ]
        ordering = ["department", "semester", "roll_number"]
    
    def __str__(self) -> str:
        return f"{self.roll_number} - {self.name} ({self.department}/{self.semester})"
    
    def to_contract(self) -> dict:
        """Contract representation for API responses."""
        return {
            "erp_id": self.erp_id,
            "roll_number": self.roll_number,
            "name": self.name,
            "email": self.email,
            "department": self.department,
            "semester": self.semester,
            "year": self.year,
            "program": self.program,
            "section_ids": list(self.section_ids),
            "is_active": self.is_active,
        }


class StudentEnrollment(models.Model):
    """Student enrollment in specific sections/courses."""
    
    student = models.ForeignKey(Student, on_delete=models.CASCADE, related_name="enrollments")
    section = models.ForeignKey(Section, on_delete=models.CASCADE, related_name="enrollments")
    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name="enrollments")
    
    # Enrollment metadata
    enrolled_at = models.DateTimeField(auto_now_add=True)
    is_active = models.BooleanField(default=True)
    grade = models.CharField(max_length=4, null=True, blank=True)  # Final grade
    
    class Meta:
        unique_together = ["student", "section", "session"]
        indexes = [
            models.Index(fields=["student", "is_active"]),
            models.Index(fields=["section", "is_active"]),
            models.Index(fields=["session", "is_active"]),
        ]
        ordering = ["-enrolled_at"]
    
    def __str__(self) -> str:
        return f"{self.student.roll_number} in {self.section.code} ({self.session.code})"
    
    def to_contract(self) -> dict:
        """Contract representation for API responses."""
        return {
            "student_id": self.student_id,
            "section_id": self.section_id,
            "session_id": self.session_id,
            "enrolled_at": self.enrolled_at.isoformat(),
            "is_active": self.is_active,
            "grade": self.grade,
        }


# =============================================================================
# OFFICIAL LAB WINDOWS MODEL (Phase 2 Enhancement)
# =============================================================================
class OfficialLabWindow(models.Model):
    """Official lab windows with department/semester specificity."""
    
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name="official_lab_windows")
    department = models.CharField(max_length=32)  # Which department this belongs to
    semester = models.CharField(max_length=16)  # "Fall 2024", "Spring 2025", etc.
    day = models.PositiveSmallIntegerField()  # 0-6 (Monday-Sunday)
    start = models.CharField(max_length=5)  # HH:MM
    end = models.CharField(max_length=5)
    
    # Metadata
    purpose = models.CharField(max_length=32, choices=[
        ("lecture", "Lecture"), ("lab", "Lab"), ("tutorial", "Tutorial"), 
        ("practical", "Practical"), ("recitation", "Recitation")
    ])
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    valid_from = models.DateField(null=True, blank=True)  # When this window becomes valid
    valid_until = models.DateField(null=True, blank=True)  # When this window expires
    
    class Meta:
        unique_together = ['room', 'department', 'semester', 'day', 'start', 'end']
        indexes = [
            models.Index(fields=['department', 'semester'], name="offic_lab_dept_sem_idx"),
            models.Index(fields=['is_active'], name="offic_lab_is_act_idx"),
            models.Index(fields=['valid_from'], name="offic_lab_val_from_idx"),
            models.Index(fields=['valid_until'], name="offic_lab_val_until_idx"),
        ]
        ordering = ["-is_active", "department", "semester", "day"]
    
    def __str__(self) -> str:
        return f"{self.room.code} {self.department}/{self.semester} {self.day} {self.start}-{self.end} ({self.purpose})"
    
    def to_contract(self) -> dict:
        """Contract representation for solver integration."""
        return {
            "room_id": self.room_id,
            "department": self.department,
            "semester": self.semester,
            "day": self.day,
            "start": self.start,
            "end": self.end,
            "purpose": self.purpose,
            "is_official": True,
            "valid": self.is_active and (
                (self.valid_from is None or timezone.now().date() >= self.valid_from) and
                (self.valid_until is None or timezone.now().date() <= self.valid_until)
            ),
        }


# =============================================================================
# END OF ENHANCED MODELS
# ============================================================================