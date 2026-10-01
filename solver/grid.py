"""A2 S2 — time grid helpers. Pure ints/HH:MM strings, no Django, no I/O.

Durations are minutes; the week is 30-minute slots, 08:00-18:00, Mon-Fri by
default. Assumption (flagged for A0): those bounds are scheduling policy, not
official room/lab timings — real timings live in `Room.windows`.
"""

from __future__ import annotations

SLOT_MIN = 30
DAY_START_MIN = 8 * 60   # 08:00
DAY_END_MIN = 18 * 60    # 18:00
SCHEDULABLE_DAYS = (0, 1, 2, 3, 4)  # fallback when no room window names a day; _schedulable_days() below derives the real set from Room.windows
DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _schedulable_days(rooms_map: dict) -> tuple[int, ...]:
    """Days referenced by any room window, falling back to Mon-Fri."""
    days = set()
    for room in rooms_map.values():
        for window in room.get("windows", ()):
            days.update(window.get("days", ()))
    return tuple(sorted(days)) if days else SCHEDULABLE_DAYS


def to_minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def to_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def start_times(duration_min: int, day_start: int = DAY_START_MIN, day_end: int = DAY_END_MIN) -> list:
    """Every slot start that lets `duration_min` finish by `day_end`."""
    return list(range(day_start, day_end - duration_min + 1, SLOT_MIN))


def overlaps(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    """Half-open intervals: touching blocks do not overlap."""
    return a_start < b_end and b_start < a_end


def idle_slots(blocks) -> int:
    """30-minute gaps between the first and last block of one resource on one day."""
    if len(blocks) < 2:
        return 0
    ordered = sorted(blocks)
    span = ordered[-1][1] - ordered[0][0]
    busy = sum(end - start for start, end in ordered)
    return max(0, -(-(span - busy) // SLOT_MIN))  # ceil
