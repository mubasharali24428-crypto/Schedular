"""A1 seam - who owns a session, and what the neighbours contribute (pure).

`services.publish_version(..., department_scoped=True)` splits one term into
one solve per department. Two questions must be answered identically by the
solver input, the validator and the export filter, or the split puts a session
in two snapshots (the failure the 2026-10-23 note records: ~40 room and ~17
teacher double-bookings) or in none:

1. **Ownership** - which department's snapshot contains a session at all?
   Single-department sessions are obvious. A merged session whose sections span
   two departments is not: it has to live in exactly ONE snapshot, so it is
   owned by the lexicographically first of its departments. That tie-break is
   arbitrary on purpose - stable, no new field, no migration, and revisitable
   without touching the solver.
2. **Contribution** - every other department's live rows are busy slots this
   solve must plan around. `fixed_rows` projects them into the frozen
   `fixed_assignments` shape both engines already honour (`solver/types.py`
   `_REQUEST_KEYS`, `solver/solver.py::_State.__init__`,
   `solver/cpsat_engine.py` fixed_state), so a split publish needs no solver
   contract change at all.

Pure dicts and lists: no Django, no ORM, no I/O - the rule `solver/scope.py`
already follows - so both answers are testable without a database.
"""
from __future__ import annotations


def session_departments(session: dict, section_depts: dict) -> set:
    """Departments owning >=1 of the session's sections.

    Falls back to the session's own `dept` when no section maps: an unmapped
    section code must not make a session ownerless and silently unpublishable.
    """
    depts = {section_depts[code] for code in (session.get("section_ids") or [])
             if code in section_depts}
    if depts:
        return depts
    owner = session.get("dept")
    return {owner} if owner else set()


def owns(session: dict, department: str, section_depts: dict) -> bool:
    """True when `department` is THE snapshot that places this session."""
    depts = session_departments(session, section_depts)
    return bool(depts) and min(depts) == department


def owned_elsewhere(session: dict, department: str, section_depts: dict) -> bool:
    """True when another department's snapshot owns this session.

    The caller supplies those sessions to its own solve as fixed busy slots
    instead of placing them again.
    """
    depts = session_departments(session, section_depts)
    return bool(depts) and min(depts) != department


def fixed_rows(rows: list) -> list:
    """Project stored assignment rows into the frozen fixed-assignment shape.

    `rows` are mappings carrying session_id/day/start/end/room_id/
    substitute_teacher plus the session's teacher_id and section_ids - no ORM
    objects, so the projected row cannot acquire a key the solver rejects.
    """
    fixed = []
    for row in rows:
        fixed.append({
            "day": row["day"],
            "start": row["start"],
            "end": row["end"],
            "room_id": row["room_id"],
            "teacher_id": row.get("substitute_teacher") or row.get("teacher_id"),
            "section_ids": list(row.get("section_ids") or []),
        })
    return fixed
