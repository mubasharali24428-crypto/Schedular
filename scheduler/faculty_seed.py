"""Test-phase faculty inventory supplied by the owner (2026-10-25).

Seven first-floor rooms plus five labs usable 11:00–17:30. Codes, display names
and capacities are PLACEHOLDERS until the owner supplies the real ones; every
lab window carries a `MOCK:` label and `source="MOCK"` because the timings are
not official yet. Data only — `manage.py seed_faculty_rooms` writes it.
"""
from __future__ import annotations

SEMESTER = "2026-ODD"
DEPARTMENT = "CSE"

# Monday–Friday; the scheduler grid is 08:00–18:00, so both edges are on-grid.
DAYS = [0, 1, 2, 3, 4]
LAB_START, LAB_END = "11:00", "17:30"

# Theory rooms carry no window (open all week, the importer's documented rule).
# Labs carry the same 11:00–17:30 window for BOTH existing export groups: a
# session's `windows_group` must match the room window's group, and the seeded
# CSE lab sessions use "freshers" and "seniors".
ROOMS = [
    {"code": "F1-R01", "name": "First-floor room 1", "capacity": 60, "type": "theory"},
    {"code": "F1-R02", "name": "First-floor room 2", "capacity": 80, "type": "theory"},
    {"code": "F1-R03", "name": "First-floor room 3", "capacity": 100, "type": "theory"},
    {"code": "F1-R04", "name": "First-floor room 4", "capacity": 120, "type": "theory"},
    {"code": "F1-R05", "name": "First-floor room 5", "capacity": 60, "type": "theory"},
    {"code": "F1-R06", "name": "First-floor room 6", "capacity": 80, "type": "theory"},
    {"code": "F1-R07", "name": "First-floor room 7", "capacity": 100, "type": "theory"},
    {"code": "F1-L01", "name": "First-floor lab 1", "capacity": 30, "type": "lab"},
    {"code": "F1-L02", "name": "First-floor lab 2", "capacity": 30, "type": "lab"},
    {"code": "F1-L03", "name": "First-floor lab 3", "capacity": 40, "type": "lab"},
    {"code": "F1-L04", "name": "First-floor lab 4", "capacity": 40, "type": "lab"},
    {"code": "F1-L05", "name": "First-floor lab 5", "capacity": 60, "type": "lab"},
]

LAB_GROUPS = ("freshers", "seniors")


def windows_for(room: dict) -> list[dict]:
    """Room windows as RoomWindow-shaped kwargs; theory rooms are open all week."""
    if room["type"] != "lab":
        return []
    return [{"days": list(DAYS), "start": LAB_START, "end": LAB_END,
             "applies_to": f"MOCK:{group}", "source": "MOCK"}
            for group in LAB_GROUPS]
