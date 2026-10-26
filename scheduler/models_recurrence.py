"""Dated recurrence layer — weekly meetings with term date ranges and per-date
exceptions (fall-2026 fixture; see docs/term_recurrence.md).

The rest of the product works on a *weekly grid*: `RoomWindow` says a room is
open Mon-Fri 08:00-18:00 and the solver places one block per session. That has
no dates, so a cancelled Monday, a moved lab, or Thanksgiving week cannot be
expressed anywhere. This module is the smallest schema that can:

* `Term` — one semester with a first/last teaching date and a wall-clock
  timezone ("America/Los_Angeles"). A term is what makes weekly patterns dated.
* `RecurringMeeting` — one weekly pattern: session + room + weekdays + HH:MM
  window + first/last date. `days` is a JSON list, the same spelling
  `RoomWindow.days` already uses; `end_date` NULL means "runs to term end".
* `MeetingException` — per-date override of one occurrence: cancelled, or
  moved (optionally to a new date/day/time/room). Exactly one row per
  (meeting, date); uniqueness is enforced here, not by the caller.
* `TermEvent` — one-time dated events (orientation, midterm review) and
  all-day closures (Thanksgiving break). A closure suppresses every occurrence
  that falls inside its inclusive date range.

Everything is additive: no existing table changes shape, the solver never
imports this module, and the fixture commands are the only writers. Expansion
and conflict math live in `scheduler/recurrence.py` as pure functions so they
are testable without a database.
"""
from __future__ import annotations

from django.db import models

DAY_HELP = "0=Mon..6=Sun, same convention as RoomWindow.days and solver grid"
DEFAULT_TIMEZONE = "America/Los_Angeles"


class Term(models.Model):
    code = models.CharField(max_length=32, unique=True)  # stable fixture id, e.g. "fall-2026"
    name = models.CharField(max_length=64, unique=True)  # display name, e.g. "Fall 2026"
    start_date = models.DateField()
    end_date = models.DateField()
    timezone = models.CharField(max_length=64, default=DEFAULT_TIMEZONE)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ("start_date", "code")
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end_date__gte=models.F("start_date")),
                name="term_end_after_start",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class TermEvent(models.Model):
    KINDS = (("event", "One-time event"), ("closure", "Closure"),
            ("booking", "Room booking"))  # 6.3: ad-hoc non-teaching room use

    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="events")
    code = models.CharField(max_length=64, unique=True)  # stable fixture id
    title = models.CharField(max_length=128)
    kind = models.CharField(max_length=10, choices=KINDS, default="event")
    start_date = models.DateField()
    end_date = models.DateField()  # == start_date for a one-time event
    all_day = models.BooleanField(default=True)
    start = models.CharField(max_length=5, blank=True)  # HH:MM, events only
    end = models.CharField(max_length=5, blank=True)
    room = models.ForeignKey(
        "scheduler.Room", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="term_events",
    )
    # Free-text location for venues with no Room row (the fixture's "Main Auditorium").
    location = models.CharField(max_length=128, blank=True)
    reason = models.TextField(blank=True)

    class Meta:
        indexes = [models.Index(fields=("term", "start_date"), name="termevent_term_start_idx")]
        ordering = ("start_date", "code")

    def __str__(self) -> str:
        return f"{self.title} ({self.start_date}~{self.end_date})"


class RecurringMeeting(models.Model):
    term = models.ForeignKey(Term, on_delete=models.CASCADE, related_name="meetings")
    code = models.CharField(max_length=64, unique=True)  # stable fixture id
    session = models.ForeignKey(
        "scheduler.Session", on_delete=models.CASCADE, related_name="recurring_meetings"
    )
    # NULL room = deliberately unassigned (the engine reports it as a warning,
    # never as a room conflict).
    room = models.ForeignKey(
        "scheduler.Room", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="recurring_meetings",
    )
    days = models.JSONField(default=list)  # e.g. [0, 2]
    start = models.CharField(max_length=5)  # HH:MM
    end = models.CharField(max_length=5)  # HH:MM; end <= start means midnight crossing
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)  # NULL = runs to term end
    timezone = models.CharField(max_length=64, default=DEFAULT_TIMEZONE)
    notes = models.TextField(blank=True)

    class Meta:
        indexes = [models.Index(fields=("term", "start_date"), name="meeting_term_start_idx")]
        ordering = ("start", "code")

    def __str__(self) -> str:
        return f"{self.code} {self.days} {self.start}-{self.end}"


class MeetingException(models.Model):
    KINDS = (("cancelled", "Cancelled"), ("moved", "Moved"))

    meeting = models.ForeignKey(RecurringMeeting, on_delete=models.CASCADE, related_name="exceptions")
    date = models.DateField()  # the date the occurrence was originally scheduled for
    kind = models.CharField(max_length=10, choices=KINDS)
    new_date = models.DateField(null=True, blank=True)  # moved: new occurrence date
    new_day = models.PositiveSmallIntegerField(null=True, blank=True)  # moved: new weekday
    new_start = models.CharField(max_length=5, blank=True)
    new_end = models.CharField(max_length=5, blank=True)
    new_room = models.ForeignKey(
        "scheduler.Room", null=True, blank=True, on_delete=models.SET_NULL,
        related_name="meeting_exceptions",
    )
    reason = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("meeting", "date"), name="one_exception_per_occurrence"),
        ]
        indexes = [models.Index(fields=("meeting", "date"), name="exception_meeting_date_idx")]
        ordering = ("date", "meeting_id")

    def __str__(self) -> str:
        return f"{self.meeting_id} {self.date} {self.kind}"
