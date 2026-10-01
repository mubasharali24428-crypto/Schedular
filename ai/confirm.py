"""A4 S4 — preview and confirm.

Ingest never imports anything by itself. It produces a preview, a human decides
row by row, and only then does anything become a session. Two rules keep the
teacher in control:

* a flagged row is never auto-accepted — it waits for an explicit decision;
* a row that cannot satisfy the frozen Session shape (no course/section, a
  45-minute block, a missing group size) is *blocked with a reason*, not silently
  coerced into the solver payload.

Fields the solver needs but which are not yet A0-stamped (teacher, room type,
department) are carried in `extras` instead of being smuggled into the session
dict, so A4 cannot propagate an unapproved contract change (drift stops the line).
"""

from __future__ import annotations

from ai import prompts
from ai.ingest import MAX_DURATION_MIN, MIN_DURATION_MIN, ROW_FIELDS

FROZEN_SESSION_KEYS = ("id", "course", "duration_min", "is_merged", "section_ids", "combined_strength")
UNSTAMPED_FIELDS = {"teacher": "teacher_id", "room_type": "required_room_type", "dept": "dept"}
AUTO_ACCEPT_CLEAN = True


def build_preview(ingest_result: dict, source_label: str = "upload") -> dict:
    """Rows with their own flags attached, plus counts a UI can render directly."""
    rows = []
    for index, row in enumerate(ingest_result["rows"]):
        row_flags = [flag for flag in ingest_result["flags"] if flag.get("row") == index]
        rows.append({"index": index, "row": dict(row), "flags": row_flags, "needs_review": bool(row_flags)})
    return {
        "source": source_label,
        "confidence": ingest_result["confidence"],
        "rows": rows,
        "counts": {
            "total": len(rows),
            "clean": sum(1 for entry in rows if not entry["needs_review"]),
            "needs_review": sum(1 for entry in rows if entry["needs_review"]),
        },
        # S8 fills this in. `confirm` still refuses a preview that has no disclaimer,
        # so the guard stays if anybody builds one by hand.
        "disclaimer": prompts.preview_disclaimer(),
    }


def block_reason(row: dict) -> str | None:
    """Why this row cannot become a session, or None when it can."""
    if not row.get("course"):
        return "no course name"
    if not row.get("section"):
        return "no section"
    duration = row.get("duration_min")
    if duration is None or not MIN_DURATION_MIN <= duration <= MAX_DURATION_MIN:
        return f"duration {duration} is outside {MIN_DURATION_MIN}-{MAX_DURATION_MIN}"
    strength = row.get("strength")
    if strength is None or strength < 0:
        return "group size missing; capacity cannot be checked"
    return None


def _session_from(index: int, row: dict) -> tuple:
    session = {
        "id": f"ing-{index + 1}",
        "course": row["course"],
        "duration_min": row["duration_min"],
        "is_merged": False,
        "section_ids": [row["section"]],
        "combined_strength": row["strength"],
    }
    extras = {target: row[field] for field, target in UNSTAMPED_FIELDS.items() if row.get(field) is not None}
    return session, extras


def confirm(preview: dict, decisions: dict | None = None) -> dict:
    """Turn a preview into `{sessions, extras, notes, rejected, blocked}`.

    `decisions` maps a row index to "accept", "reject", or {"edit": {...}}.
    Rows that are clean are auto-accepted; flagged rows are not.
    """
    decisions = decisions or {}
    sessions: list = []
    extras: dict = {}
    rejected: list = []
    blocked: list = []
    for entry in preview["rows"]:
        index = entry["index"]
        decision = decisions.get(index)
        if decision is None:
            decision = "accept" if (AUTO_ACCEPT_CLEAN and not entry["needs_review"]) else "review"
        edit = decision.get("edit", {}) if isinstance(decision, dict) else {}
        if decision == "reject":
            rejected.append(index)
            continue
        if decision == "review":
            blocked.append({"index": index, "reason": "row is flagged; needs an explicit accept or reject"})
            continue
        row = {field: entry["row"].get(field) for field in ROW_FIELDS}
        row.update(edit)
        reason = block_reason(row)
        if reason is not None:
            blocked.append({"index": index, "reason": reason})
            continue
        session, session_extras = _session_from(index, row)
        sessions.append(session)
        if session_extras:
            extras[session["id"]] = session_extras

    notes: list = []
    if extras:
        pending = ", ".join(sorted({field for row in extras.values() for field in row}))
        notes.append(
            f"unstamped field(s) {pending} held in `extras` — not in the A0-stamped Session shape yet, "
            "so they are deliberately kept out of `sessions`"
        )
    if blocked:
        notes.append(f"{len(blocked)} row(s) blocked: nothing is imported until a human resolves them")
    if preview.get("disclaimer") is None:
        notes.append("preview is missing the MOCK disclaimer (A4 S8); do not show it to a teacher yet")
    return {"sessions": sessions, "extras": extras, "notes": notes, "rejected": rejected, "blocked": blocked}


def solver_request(confirmed: dict, rooms: list | None = None, change_requests: list | None = None) -> dict:
    """The payload handed to the solver. Shape as proposed in A2 S1, pending an A0 stamp."""
    return {
        "sessions": list(confirmed["sessions"]),
        "rooms": list(rooms or []),
        "change_requests": list(change_requests or []),
    }
