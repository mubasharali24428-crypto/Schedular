"""Phase 5.7 — the one canonical HH:MM / day representation.

Before this, every layer re-rolled its own: `views_ui._minutes`, the same
helper in services, `import_rooms._mins`, `_hhmm` in export/shadow, and the
solver's own minute math. Storage stays `HH:MM` CharFields (additive — the
frozen solver contract and every export read those strings), but parsing,
formatting, overlap and duration now have exactly one definition, so a "9:00"
that one helper accepted and another silently mis-parsed cannot happen again.

Free-text `semester` labels get the same treatment: `TermLabel` parses and
renders ("fall-2026" <-> "Fall 2026") so rollover (6.1) and analytics compare
terms canonically without rewriting any stored row.
"""
from __future__ import annotations

from typing import NamedTuple
import re

DAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DAY_LOOKUP = {name.lower(): i for i, name in enumerate(DAY_NAMES)}
DAY_LOOKUP.update({"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
                   "friday": 4, "saturday": 5, "sunday": 6})

GRID_START, GRID_END, GRID_STEP = 8 * 60, 18 * 60, 30  # solver/grid.py


def parse_hhmm(value) -> int | None:
    """"HH:MM" -> minutes since midnight; anything else -> None (never raises)."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value if 0 <= value < 24 * 60 else None
    text = str(value or "").strip()
    hh, sep, mm = text.partition(":")
    if not sep or not hh.isdigit() or not mm.isdigit():
        return None
    hours, minutes = int(hh), int(mm)
    if hours > 23 or minutes > 59:
        return None
    return hours * 60 + minutes


def format_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def parse_day(value) -> int | None:
    """0-6 int or day name (any case, 3-letter or full) -> 0-6; else None."""
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 6:
        return value
    return DAY_LOOKUP.get(str(value or "").strip().lower())


class TimeSlot(NamedTuple):
    """A placed block's [start, end) minutes on the weekly grid."""

    day: int
    start: int
    end: int

    @classmethod
    def parse(cls, day, start, end) -> "TimeSlot | None":
        d, s, e = parse_day(day), parse_hhmm(start), parse_hhmm(end)
        if d is None or s is None or e is None or e <= s:
            return None
        return cls(d, s, e)

    def overlaps(self, other: "TimeSlot") -> bool:
        return self.day == other.day and max(self.start, other.start) < min(self.end, other.end)

    @property
    def duration(self) -> int:
        return self.end - self.start

    def start_hhmm(self) -> str:
        return format_hhmm(self.start)

    def end_hhmm(self) -> str:
        return format_hhmm(self.end)


class TermLabel(NamedTuple):
    """("fall", 2026) <-> "Fall 2026" / "fall-2026" — canonical, sortable."""

    season: str
    year: int

    @classmethod
    def parse(cls, value: str) -> "TermLabel | None":
        if not isinstance(value, str):
            return None
        match = re.fullmatch(r"(fall|autumn|spring|summer|winter)[\s_-]*(\d{4})",
                             value.strip(), re.IGNORECASE)
        if match is None:
            return None
        season, year = match.groups()
        season = season.lower()
        if season == "autumn":
            season = "fall"
        return cls(season, int(year))

    def display(self) -> str:
        return f"{self.season.capitalize()} {self.year}"

    def code(self) -> str:
        return f"{self.season}-{self.year}"

    def next_term(self) -> "TermLabel":
        follows = {"winter": ("spring", 0), "spring": ("summer", 0),
                   "summer": ("fall", 0), "fall": ("spring", 1)}
        season, bump = follows[self.season]
        return TermLabel(season, self.year + bump)

    def __lt__(self, other: "TermLabel") -> bool:
        order = {"winter": 0, "spring": 1, "summer": 2, "fall": 3}
        return (self.year, order[self.season]) < (other.year, order[other.season])

    def __le__(self, other):
        return self == other or self < other

    def __gt__(self, other):
        return not self <= other

    def __ge__(self, other):
        return not self < other
