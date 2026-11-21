"""A2 S4 — room window rules. Pure functions, no Django, no I/O.

`Room.windows` are runtime data, never hardcoded timings. A room with an empty
window list is open all week; a room with windows is only usable inside one of
them. Windows prefilled from mock data carry `applies_to` prefixed `MOCK:`
(freshers 11:00-14:00, seniors 14:30-17:30 are MOCK ONLY per AGENTS.md) — the
solver consumes them as data and labels every conflict it derives from them.
Group identity ignores `MOCK:`/`OFFICIAL:` provenance prefixes; `is_mock` stays MOCK-only.
"""

from __future__ import annotations

from solver.grid import SCHEDULABLE_DAYS, start_times, to_minutes

MOCK_PREFIX = "mock:"
OFFICIAL_PREFIX = "official:"


def is_mock(window: dict) -> bool:
    """True when a window is prefill data, not an official timing."""
    return window["applies_to"].strip().lower().startswith(MOCK_PREFIX)


def _strip_provenance(label: str) -> str:
    """MOCK:/OFFICIAL: prefix removed, lowercased — group identity for matching."""
    label = (label or "").strip()
    if label.lower().startswith(MOCK_PREFIX):
        label = label[len(MOCK_PREFIX):]
    if label.lower().startswith(OFFICIAL_PREFIX):
        label = label[len(OFFICIAL_PREFIX):]
    return label.strip().lower()


def group_of(window: dict) -> str:
    """Window group with provenance prefixes stripped, for matching."""
    return _strip_provenance(window["applies_to"])


def window_allows(window: dict, day: int, start: int, end: int) -> bool:
    return day in window["days"] and to_minutes(window["start"]) <= start and end <= to_minutes(window["end"])


def allows(windows: list, day: int, start: int, end: int, group: str | None = None) -> bool:
    """Is this slot inside a matching window? Empty window list = no restriction.

    Matching strips provenance prefixes on BOTH sides: a session stored with the
    importer-enforced verbatim label ("OFFICIAL:freshers") matches an
    "OFFICIAL:freshers" (or "MOCK:freshers") window. Comparing the raw session
    label against the stripped window group (the old behavior) made every
    imported prefixed session unplaceable.
    """
    if not windows:
        return True
    for window in windows:
        if group is not None and group_of(window) != _strip_provenance(group):
            continue
        if window_allows(window, day, start, end):
            return True
    return False


def any_slot_open(windows: list, group: str | None, duration_min: int) -> bool:
    """Could this room ever host a block of `duration_min`, ignoring other bookings?"""
    if not windows:
        return True
    for day in SCHEDULABLE_DAYS:
        for start in start_times(duration_min):
            if allows(windows, day, start, start + duration_min, group):
                return True
    return False


def has_mock(windows: list) -> bool:
    return any(is_mock(window) for window in windows)
