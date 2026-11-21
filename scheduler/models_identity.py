"""Phase 5.8 — explicit ERP-bound student identity links.

The old student views fell back to `Student.name__iexact` on the account's
full name or username: anyone whose name collided with a student's (or whose
username was set to one) read that student's timetable — a loose binding the
roadmap calls out. Here an account reaches a Student row ONLY through an
approved link row, requested against the student's ERP id and accepted by an
admin. The name fallback is gone.
"""
from django.conf import settings
from django.db import models
from django.utils import timezone

LINK_STATUSES = (("pending", "pending"), ("approved", "approved"), ("denied", "denied"))


class StudentIdentityLink(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name="student_link")
    student = models.ForeignKey("scheduler.Student", on_delete=models.CASCADE,
                                related_name="identity_links")
    status = models.CharField(max_length=10, choices=LINK_STATUSES, default="pending")
    note = models.CharField(max_length=200, blank=True, default="")
    requested_at = models.DateTimeField(default=timezone.now)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.CharField(max_length=128, blank=True, default="")

    class Meta:
        indexes = [models.Index(fields=("status",), name="studentlink_status_idx")]

    def __str__(self) -> str:
        return f"{self.user}:{self.student.roll_number}:{self.status}"
