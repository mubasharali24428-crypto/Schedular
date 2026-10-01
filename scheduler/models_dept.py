"""P23 — per-department grids without new columns (A1).

Sections already carry (semester, department); rooms carry home_dept (a soft
preference, never a hard block — rooms stay shared cross-faculty). Sessions
carry no department column, so `sessions_for` resolves scope through the only
existing path: Session.section_ids codes -> Section.department. No migration.
"""
from __future__ import annotations

from scheduler.models import Room, Session
from scheduler.models_section import Section


def section_codes_for(department: str, semester: str | None = None) -> set[str]:
    """Section codes owned by (department[, semester])."""
    qs = Section.objects.filter(department=department)
    if semester is not None:
        qs = qs.filter(semester=semester)
    return set(qs.values_list("code", flat=True))


def sessions_for(department: str, semester: str | None = None) -> list:
    """Sessions touching `department` (section_ids overlap its section codes).

    Python-side overlap: section_ids is a JSON list, so one pass in code order
    beats a backend-specific JSON query. Sessions with no known codes belong
    to no department's grid.
    """
    codes = section_codes_for(department, semester)
    return [s for s in Session.objects.order_by("code") if set(s.section_ids or []) & codes]


def rooms_for(department: str):
    """Rooms homed to `department` (grid filter only — the solver still sees all rooms)."""
    return Room.objects.filter(home_dept=department).order_by("code")
