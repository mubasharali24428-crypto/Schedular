"""A1 S11-R3 — disruption repair against the published snapshot (decisions D1/D2).

One implementation, two callers (this API and the R4 view): read the published
version's stored assignments, run A2's `plan_reschedule`, and — on `apply` — persist
the repaired rows under a brand-new DRAFT `TimetableVersion`. Published/archived rows
are never touched (they export exactly what was published); publishing the repaired
draft follows the normal supersede flow.

Events are sorted deterministically before planning (spec §2.1). Audit logging and
UI messages belong to the caller, where the request context lives. `apply` never
publishes: a draft is reviewable, and publishing stays the guarded step (D2).
"""

from __future__ import annotations

from scheduler.assignments_api import solver_request_from_db, store_assignments
from scheduler.models_assignments import DisruptionEvent
from scheduler.models_version import TimetableVersion
from solver.reschedule import plan_reschedule


class RescheduleError(Exception):
    """The repair flow cannot run (e.g. nothing is published yet)."""


def published_version(semester: str | None = None, department: str | None = None) -> TimetableVersion | None:
    """The published version to repair.

    No args = today's global-latest behavior (raises when nothing is published).
    Scoped = that (semester, department)'s published version, or None when the
    term has none yet — dual-published terms resolve per dept (P30).
    """
    if semester is None and department is None:
        version = TimetableVersion.objects.filter(state="published").order_by("-id").first()
        if version is None:
            raise RescheduleError("no published version to repair - publish a draft first")
        return version
    query = TimetableVersion.objects.filter(state="published")
    if semester is not None:
        query = query.filter(semester=semester)
    if department is not None:
        query = query.filter(department=department)
    return query.order_by("-id").first()


def _event_sort_key(event):
    if not isinstance(event, dict):
        return ("~", "", "", -1, "")  # sorts last; the plan gate rejects it next
    day = event.get("day")
    if day is None:
        week = event.get("days") or []
        day = week[0] if week else None
    session = event.get("session")
    return (
        str(event.get("kind") or ""),
        str(event.get("room") or ""),
        str(event.get("teacher") or ""),
        day if isinstance(day, int) and not isinstance(day, bool) else -1,
        str(session.get("id") or "") if isinstance(session, dict) else "",
    )


def _snapshot(version: TimetableVersion) -> list[dict]:
    """Stored snapshot rows in the frozen assignment shape (Meta order, stable)."""
    return [
        {
            "session_id": row.session_id,
            "day": row.day,
            "start": row.start,
            "end": row.end,
            "room_id": row.room_id,
            "part_index": row.part_index,
        }
        for row in version.assignments.all()
    ]


def preview(events: list) -> dict:
    """Repair plan for the published snapshot — writes NOTHING.

    Returns `plan_reschedule`'s `{assignments, changes, conflicts, stats}`.
    """
    return _plan(events, published_version())


def apply(events: list, created_by: str = "admin") -> tuple[TimetableVersion, dict]:
    """Persist the repair as a NEW draft version; returns `(draft, stats)`.

    Conflicts never block `apply` — a draft is reviewable and publishing stays the
    guarded step — but this function never publishes and never mutates published rows.
    """
    version = published_version()
    plan = _plan(events, version)
    draft = TimetableVersion.objects.create(
        semester=version.semester, department=version.department, state="draft"
    )
    store_assignments(draft, plan["assignments"])
    _record_disruption_events(draft, events, plan, created_by)
    return draft, plan["stats"]


def _record_disruption_events(draft: TimetableVersion, events: list, plan: dict, created_by: str) -> None:
    """Create DisruptionEvent rows from the repair plan's events and changes."""
    changes_by_session: dict[str, dict] = {}
    for change in plan.get("changes", []):
        changes_by_session.setdefault(change["session_id"], []).append(change)

    affected_sessions = list(changes_by_session.keys())
    substitute_map = {}
    for row in plan.get("assignments", []):
        sub = row.get("substitute_teacher")
        if sub:
            substitute_map[row["session_id"]] = sub

    absent_ids = sorted({  # P38: N absent teachers collapse to ONE bulk row
        event["teacher"] for event in events
        if isinstance(event, dict) and event.get("kind") == "instructor_absent" and event.get("teacher")
    })
    if absent_ids:
        DisruptionEvent.objects.create(
            version=draft,
            event_type="teacher_absent_bulk" if len(absent_ids) > 1 else "teacher_absent",
            scope={"teacher_ids": absent_ids},
            affected_sessions=affected_sessions,
            substitute_map=substitute_map,
            created_by=created_by[:64],
        )

    for event in events:
        if not isinstance(event, dict):
            continue
        kind = event.get("kind")
        if kind == "instructor_absent":
            continue  # collapsed into the single row above
        if kind not in ("room_unavailable", "equipment_failure", "extra_class"):
            continue
        if kind in ("room_unavailable", "equipment_failure"):
            event_type = "room_closed"
            week = event.get("days") if isinstance(event.get("days"), list) else [event.get("day")]
            scope = {"room_ids": [event["room"]], "days": sorted(week)}
        else:  # extra_class
            event_type = "teacher_absent"  # extra_class is a new session, not a disruption type
            scope = {"teacher_ids": [event["session"].get("teacher_id", "")]}

        DisruptionEvent.objects.create(
            version=draft,
            event_type=event_type,
            scope=scope,
            affected_sessions=affected_sessions,
            substitute_map=substitute_map,
            created_by=created_by[:64],
        )


def _plan(events: list, version: TimetableVersion) -> dict:
    ordered = sorted(events, key=_event_sort_key) if isinstance(events, list) else events
    return plan_reschedule(solver_request_from_db(), _snapshot(version), ordered)


# AI PROPOSAL INTEGRATION FUNCTIONS

def apply_ai_proposal(proposal_id: int, created_by: str = "ai_assistant") -> tuple[TimetableVersion, dict]:
    """Apply an AI proposal as a reschedule action.
    
    Converts an AI proposal to reschedule API format and executes the repair.
    This is called when an AI-generated proposal is approved by the user.
    """
    from ai.proposal_manager import Proposal
    
    proposal = Proposal.objects.get(id=proposal_id)
    
    if proposal.status != ProposalStatus.APPROVED:
        raise RescheduleError(f"Proposal {proposal_id} is not approved (status: {proposal.status})")
    
    # Convert AI proposal to reschedule events
    events = _convert_proposal_to_events(proposal)
    
    # Apply using existing reschedule API
    return apply(events, created_by)


def _convert_proposal_to_events(proposal: Proposal) -> list:
    """Convert an AI proposal to reschedule API event format."""
    events = []
    
    # Extract AI result data
    ai_result = proposal.ai_result
    
    # Handle different AI tool result formats
    if proposal.tool_name == "propose_move":
        # Process session move proposal
        session_id = ai_result.get("session_id")
        new_day = ai_result.get("day")
        new_start = ai_result.get("start")
        new_room = ai_result.get("room_id")
        reason = ai_result.get("reason")
        
        if new_day is not None and new_start is not None:
            event = {
                "kind": "extra_class",  # Session move treated as new session
                "session": {
                    "id": session_id,
                    "teacher_id": ai_result.get("teacher_id", ""),
                    "room_type": ai_result.get("room_type", "theory"),
                },
                "day": new_day,
                "start": new_start,
                "end": ai_result.get("end", ""),
                "room": new_room,
                "reason": reason or "AI-generated scheduling change",
            }
            events.append(event)
            
    elif proposal.tool_name == "check_clash":
        # Process clash analysis - could generate a conflict event
        conflicts = ai_result.get("conflicts", [])
        for conflict in conflicts:
            event = {
                "kind": "equipment_failure",  # Generic disruption type
                "room": conflict.get("room_id"),
                "day": conflict.get("day"),
                "start": conflict.get("start"),
                "reason": conflict.get("description", "AI-detected scheduling conflict"),
            }
            events.append(event)
            
    elif proposal.tool_name == "find_free_slot":
        # Process free slot recommendation
        free_slots = ai_result.get("slots", [])
        for slot in free_slots:
            event = {
                "kind": "extra_class",  # Suggested new session
                "session": {
                    "id": ai_result.get("session_id"),
                    "teacher_id": ai_result.get("teacher_id", ""),
                    "room_type": ai_result.get("room_type", "theory"),
                },
                "day": slot.get("day"),
                "start": slot.get("start"),
                "end": slot.get("end"),
                "room": slot.get("room_id"),
                "reason": "AI-recommended free slot for scheduling",
            }
            events.append(event)
    
    return events


def get_ai_tool_specs() -> dict:
    """Get AI tool specifications for the UI."""
    from ai.tools import TOOLS
    
    return {
        "tools": {
            name: {
                "kind": spec["kind"],
                "summary": spec["summary"],
                "writes_timetable": spec["writes_timetable"],
                "args": spec["args"],
            }
            for name, spec in TOOLS.items()
        }
    }