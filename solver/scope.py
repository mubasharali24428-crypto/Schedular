"""A2 P24 — department scope filter (pure dicts; no Django, no ORM, no I/O).

Solver-side mirror of A1's seam: `section_depts` (section code -> department)
is Section truth passed in by A1, never queried here. Sessions are kept iff
>=1 of their section_ids maps to `department`; rooms stay UNFILTERED (shared
cross-faculty by domain rule). ChangeRequests carry no session id, so they
filter by teacher (kept iff their teacher teaches a scoped session — the same
link `repair._target` uses). Returns (scoped_request, dropped_change_requests)
so the frozen shape gains no keys. Stable input order; no randomness.
"""

from __future__ import annotations


def for_department(request: dict, department: str, section_depts: dict) -> tuple:
    """Scope a frozen-shape request to one department (see module docstring)."""
    owned = {code for code, dept in section_depts.items() if dept == department}
    scoped = [s for s in request.get("sessions", []) if owned & set(s.get("section_ids") or [])]
    teachers = set()
    for session in scoped:
        if session.get("teacher_id"):
            teachers.add(session["teacher_id"])
    changes = request.get("change_requests", [])
    kept = [c for c in changes if c.get("teacher") in teachers]
    scoped_request = {
        "sessions": list(scoped),
        "rooms": list(request.get("rooms", [])),
        "change_requests": list(kept),
    }
    return scoped_request, len(changes) - len(kept)
