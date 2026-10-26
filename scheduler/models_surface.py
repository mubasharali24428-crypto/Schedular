"""Phase 6 — new surface models: exam sittings (6.2) and scoped blackouts (6.4).

Swap consent (6.5) extends ChangeRequest in models.py (kind + counterpart
columns); room bookings (6.3) reuse TermEvent with a new "booking" kind.
"""
from django.db import models
from django.utils import timezone

EXAM_STATUS = (("planned", "Planned"), ("seated", "Seated"), ("cancelled", "Cancelled"))
BLACKOUT_SCOPES = (("global", "Everything"), ("room_type", "Room type"),
                   ("department", "Department"), ("room", "One room"))


class ExamSitting(models.Model):
    """One exam sitting on the weekly grid (6.2): room + slot + invigilator.

    Students come from the linked session's enrollments — the no-overlap rule
    (a student cannot sit two exams at once) is enforced in
    services.create_exam_sitting against every overlapping sitting.
    """
    code = models.CharField(max_length=32, unique=True)
    title = models.CharField(max_length=128)
    session = models.ForeignKey("scheduler.Session", null=True, blank=True,
                                on_delete=models.SET_NULL, related_name="exam_sittings")
    day = models.PositiveSmallIntegerField()  # 0=Mon..6=Sun, same grid
    start = models.CharField(max_length=5)  # HH:MM
    end = models.CharField(max_length=5)
    room = models.ForeignKey("scheduler.Room", on_delete=models.PROTECT,
                             related_name="exam_sittings")
    invigilator = models.CharField(max_length=128, blank=True, default="")
    expected_strength = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=EXAM_STATUS, default="planned")
    created_by = models.CharField(max_length=128, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("day", "start", "code")
        indexes = [models.Index(fields=("day", "start"), name="exam_day_start_idx")]

    def __str__(self) -> str:
        return f"{self.code} {self.start}-{self.end}"


class Blackout(models.Model):
    """A dated closure scoped to what it closes (6.4).

    scope global = the institution; room_type = e.g. all labs (maintenance
    week); department; room. Checks live in services.blackouts_for(room, date)
    — booking and exam creation refuse inside an active blackout.
    """
    scope_kind = models.CharField(max_length=12, choices=BLACKOUT_SCOPES, default="global")
    scope_value = models.CharField(max_length=32, blank=True, default="")
    first_date = models.DateField()
    last_date = models.DateField()
    reason = models.CharField(max_length=200, blank=True, default="")
    created_by = models.CharField(max_length=128, blank=True, default="")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ("first_date",)
        constraints = [
            models.CheckConstraint(condition=models.Q(last_date__gte=models.F("first_date")),
                                   name="blackout_last_after_first"),
        ]

    def __str__(self) -> str:
        scope = self.scope_value or self.scope_kind
        return f"{scope} {self.first_date}..{self.last_date}"

    def covers(self, room, on_date) -> bool:
        """Does this blackout close `room` (a Room instance) on `on_date`?"""
        if not (self.first_date <= on_date <= self.last_date):
            return False
        if self.scope_kind == "global":
            return True
        if self.scope_kind == "room":
            return room is not None and room.code == self.scope_value
        if self.scope_kind == "room_type":
            return room is not None and room.type == self.scope_value
        if self.scope_kind == "department":
            return room is not None and room.home_dept == self.scope_value
        return False
