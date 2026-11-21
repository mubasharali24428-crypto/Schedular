"""Phase 3 power tools — teacher qualifications and availability preferences.

Two small tables behind the scheduling power tools:

* `TeacherSkill` (3.1) — which teacher can teach which course. One row per
  (teacher, course); the substitute flow (3.2) refuses to suggest anyone not
  listed here, and the skills audit flags assignments whose teacher lacks the
  course. Names live in the same space as `Session.teacher` (an AppUser
  display name or auth username), so matching stays string-based exactly like
  every other teacher link in this codebase.
* `TeacherAvailability` (3.9) — weekly windows a teacher prefers or wants to
  avoid. Soft only: the solver ranks around them, never blocks on them, and
  my_timetable reports the honored share. Windows are per-week recurring
  (day 0=Mon..6=Sun + HH:MM bounds on the same 08:00-18:00 half-hour grid the
  solver uses).

Both are additive: no existing model changes, and every reader treats an
empty table as "no constraints known", not as an error.
"""
from django.db import models

DAY_CHOICES = tuple((i, name) for i, name in enumerate(
    ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")))
KIND_CHOICES = (("prefer", "Preferred"), ("avoid", "Avoided"))


class TeacherSkill(models.Model):
    teacher = models.CharField(max_length=128)
    course = models.CharField(max_length=128)
    note = models.CharField(max_length=256, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("teacher", "course"), name="unique_skill_per_teacher_course"),
        ]
        indexes = [
            models.Index(fields=("teacher",), name="teacherskill_teacher_idx"),
            models.Index(fields=("course",), name="teacherskill_course_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.teacher} teaches {self.course}"


class TeacherAvailability(models.Model):
    teacher = models.CharField(max_length=128)
    day = models.PositiveSmallIntegerField(choices=DAY_CHOICES)  # 0=Mon..6=Sun
    start = models.CharField(max_length=5)  # HH:MM
    end = models.CharField(max_length=5)  # HH:MM
    kind = models.CharField(max_length=8, choices=KIND_CHOICES, default="avoid")
    note = models.CharField(max_length=256, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("teacher", "day", "start", "end", "kind"),
                name="unique_availability_window",
            )
        ]
        indexes = [
            models.Index(fields=("teacher", "day"), name="availability_teacher_day_idx"),
        ]
        ordering = ("teacher", "day", "start")

    def __str__(self) -> str:
        return f"{self.teacher} {self.kind} {self.day} {self.start}-{self.end}"


class QualitySnapshot(models.Model):
    """D1 — one quality point-in-time for a version (the publish-trend series).

    Recorded on every publish (inside the publish transaction) and runnable
    standalone via record_quality_snapshot for backfills; the trend command
    and the regression alert read these rows read-only. Denormalized
    semester/department so a trend query never joins.
    """
    version = models.ForeignKey("scheduler.TimetableVersion", on_delete=models.CASCADE,
                                related_name="quality_snapshots")
    semester = models.CharField(max_length=64)
    department = models.CharField(max_length=64)
    score = models.IntegerField()  # publish_scorecard's 0-100
    blocked = models.BooleanField(default=False)
    hard = models.PositiveIntegerField(default=0)
    warnings = models.PositiveIntegerField(default=0)
    coverage = models.PositiveIntegerField(default=0)  # placed, same units as scorecard
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [
            models.Index(fields=("department", "semester", "-created_at"),
                         name="quality_trend_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.semester}/{self.department} score {self.score} @ {self.created_at:%Y-%m-%d %H:%M}"
