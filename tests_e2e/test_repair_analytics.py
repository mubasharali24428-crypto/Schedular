"""A5 P39 — repair analytics trend over DisruptionEvent rows (closes Phase 3).

Builds events through the real `reschedule_api.apply` path (the
`test_reschedule_api.py` idiom), converts rows to plain dicts, and checks
`trend()` rows / summary math. Deleting the draft cascades to its rows.
"""

from __future__ import annotations

import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402

from export.repair_analytics import trend  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402
from scheduler.reschedule_api import apply, preview, published_version  # noqa: E402


@pytest.fixture(scope="module")
def seeded():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    drafts_before = set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True))
    yield
    TimetableVersion.objects.filter(state="draft").exclude(id__in=drafts_before).delete()


def _as_dict(event, changes=None):
    row = {
        "created_at": event.created_at.isoformat(),
        "event_type": event.event_type,
        "affected_sessions": list(event.affected_sessions),
        "substitute_map": dict(event.substitute_map),
    }
    if changes is not None:
        row["changes"] = changes
    return row


def test_trend_over_applied_repairs(seeded):
    pair = sorted({(row.room_id, row.day) for row in published_version().assignments.all()})[0]
    room, day = pair
    plan = preview([{"kind": "room_unavailable", "room": room, "day": day}])
    draft, _stats = apply([{"kind": "room_unavailable", "room": room, "day": day}])
    assert draft.disruption_events.count() >= 1

    report = trend([_as_dict(e, plan["changes"]) for e in draft.disruption_events.all()])

    assert len(report["rows"]) == draft.disruption_events.count()
    assert report["rows"][0]["event_type"] == "room_closed"
    assert report["summary"]["repairs"] == len(report["rows"])
    assert report["summary"]["total_affected"] == sum(r["affected"] for r in report["rows"])
    assert report["summary"]["total_substitutes"] == sum(r["substitutes"] for r in report["rows"])
    assert report["summary"]["escalated_count"] == sum(
        1 for c in plan["changes"] if c.get("escalated") is True)


def test_trend_escalated_counts_flagged_changes_only():
    report = trend([
        {"created_at": "t1", "event_type": "room_closed",
         "affected_sessions": ["S1"], "substitute_map": {},
         "changes": [{"session_id": "S1", "escalated": True}, {"session_id": "S2"}]},
        {"created_at": "t2", "event_type": "teacher_absent",
         "affected_sessions": [], "substitute_map": {"S1": "T9"}},
    ])
    assert report["summary"] == {
        "repairs": 2, "total_affected": 1, "total_substitutes": 1, "escalated_count": 1,
    }
    assert trend([])["summary"] == {"repairs": 0, "total_affected": 0,
        "total_substitutes": 0, "escalated_count": 0}
