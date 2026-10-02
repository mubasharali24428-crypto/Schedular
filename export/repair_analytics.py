"""A5 P39 — repair analytics: change-rate trend across repairs. Pure, no Django/ORM."""
from __future__ import annotations


def trend(events: list) -> dict:
    """Per-repair rows + summary from plain DisruptionEvent dicts.

    Input: `created_at`, `event_type`, `affected_sessions` (list),
    `substitute_map` (dict), optional `changes` (`escalated: True` marks
    unrepairable blocks; missing counts as zero). Output: `{rows:
    [{created_at, event_type, affected, substitutes}], summary: {repairs,
    total_affected, total_substitutes, escalated_count}}` (input order kept).
    """
    rows = []
    total_affected = 0
    total_substitutes = 0
    escalated_count = 0
    for event in events:
        affected = event.get("affected_sessions") or []
        substitutes = event.get("substitute_map") or {}
        changes = event.get("changes") or []
        rows.append({
            "created_at": event.get("created_at"),
            "event_type": event.get("event_type"),
            "affected": len(affected),
            "substitutes": len(substitutes),
        })
        total_affected += len(affected)
        total_substitutes += len(substitutes)
        escalated_count += sum(
            1 for change in changes
            if isinstance(change, dict) and change.get("escalated") is True
        )
    return {
        "rows": rows,
        "summary": {
            "repairs": len(rows),
            "total_affected": total_affected,
            "total_substitutes": total_substitutes,
            "escalated_count": escalated_count,
        },
    }
