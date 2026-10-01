"""A1 S5 — timetable versions (draft->published->archived) + reserved auth fields."""
from django.db import models

VERSION_STATES = (("draft", "Draft"), ("published", "Published"), ("archived", "Archived"))


class TimetableVersion(models.Model):
    semester = models.CharField(max_length=16)
    department = models.CharField(max_length=32)
    state = models.CharField(max_length=10, choices=VERSION_STATES, default="draft")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Drafts are unlimited (Admin iterates); exactly one published version
        # per semester+department, so publishing supersedes instead of colliding.
        constraints = [
            models.UniqueConstraint(
                fields=("semester", "department"),
                condition=models.Q(state="published"),
                name="unique_published_per_term",
            )
        ]

    def __str__(self) -> str:
        return f"{self.semester}/{self.department}:{self.state}"


class AppUser(models.Model):
    """Auth deferred; fields reserved so no rework later."""

    name = models.CharField(max_length=128)
    role = models.CharField(max_length=16, default="teacher")
    erp_id = models.CharField(max_length=64, null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.name}:{self.role}"
