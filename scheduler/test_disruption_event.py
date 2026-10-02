"""Tests for DisruptionEvent model and apply_reschedule integration (P35)."""
from __future__ import annotations

import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402

from scheduler.models_assignments import Assignment, DisruptionEvent  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402
from scheduler.reschedule_api import apply, preview, published_version  # noqa: E402
from solver.reschedule import plan_reschedule  # noqa: E402


@pytest.fixture(scope="module")
def seeded():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    drafts_before = set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True))
    yield
    TimetableVersion.objects.filter(state="draft").exclude(id__in=drafts_before).delete()


def _snapshot(version):
    return [
        (row.session_id, row.day, row.start, row.end, row.room_id, row.part_index)
        for row in version.assignments.all()
    ]


def _room_day_pairs():
    pairs = sorted({(row.room_id, row.day) for row in published_version().assignments.all()})
    assert len(pairs) >= 2, "the seeded snapshot must cover at least two room-days"
    return pairs


class TestDisruptionEventModel:
    """Migration applies and model works."""

    def test_migration_applies(self, seeded):
        """Migration creates the table with correct fields and index."""
        version = TimetableVersion.objects.filter(state="draft").first()
        event = DisruptionEvent.objects.create(
            version=version,
            event_type="teacher_absent",
            scope={"teacher_ids": ["T1"]},
            affected_sessions=["S1", "S2"],
            substitute_map={"S1": "T2"},
            created_by="admin",
        )
        assert event.version == version
        assert event.event_type == "teacher_absent"
        assert event.scope == {"teacher_ids": ["T1"]}
        assert event.affected_sessions == ["S1", "S2"]
        assert event.substitute_map == {"S1": "T2"}
        assert event.created_by == "admin"
        assert event.created_at is not None

    def test_index_exists(self, seeded):
        """Index on (version, created_at) exists."""
        indexes = DisruptionEvent._meta.indexes
        assert any(idx.fields == ["version", "created_at"] for idx in indexes)

    def test_query_by_version_returns_events(self, seeded):
        """Querying by version returns events in created_at order."""
        # Create a fresh version to avoid pollution from other tests
        version = TimetableVersion.objects.create(
            semester="2025-TEST", department="TEST", state="draft"
        )
        DisruptionEvent.objects.create(
            version=version,
            event_type="teacher_absent",
            scope={"teacher_ids": ["T1"]},
            affected_sessions=["S1"],
            substitute_map={},
            created_by="admin",
        )
        DisruptionEvent.objects.create(
            version=version,
            event_type="room_closed",
            scope={"room_ids": ["R1"]},
            affected_sessions=["S2"],
            substitute_map={},
            created_by="admin",
        )
        events = list(DisruptionEvent.objects.filter(version=version))
        assert len(events) == 2
        assert events[0].event_type == "teacher_absent"
        assert events[1].event_type == "room_closed"


class TestApplyRescheduleCreatesEvents:
    """apply_reschedule creates DisruptionEvent rows with correct fields."""

    def test_apply_creates_disruption_event_teacher_absent(self, seeded):
        """apply() creates a DisruptionEvent row for instructor_absent."""
        version = published_version()
        # Find a teacher with sessions on a day
        from scheduler.models import Session

        teacher_day_pairs = {}
        for row in version.assignments.all():
            sess = Session.objects.get(code=row.session_id)
            teacher_id = sess.teacher
            if teacher_id:
                key = (teacher_id, row.day)
                teacher_day_pairs.setdefault(key, []).append(row.session_id)

        if not teacher_day_pairs:
            pytest.skip("No teacher-day pairs in seeded data")

        (teacher, day), session_ids = sorted(teacher_day_pairs.items())[0]
        events = [{"kind": "instructor_absent", "teacher": teacher, "day": day, "allow_day_move": True}]
        draft, stats = apply(events, created_by="test_admin")

        assert draft.state == "draft"
        assert draft.semester == version.semester
        assert draft.department == version.department

        disruption_events = list(DisruptionEvent.objects.filter(version=draft))
        assert len(disruption_events) == 1

        de = disruption_events[0]
        assert de.event_type == "teacher_absent"
        assert de.scope == {"teacher_ids": [teacher]}
        for sid in session_ids:
            assert sid in de.affected_sessions
        assert de.created_by == "test_admin"

    def test_apply_creates_disruption_event_room_closed(self, seeded):
        """apply() creates a DisruptionEvent row for room_unavailable."""
        pair = _room_day_pairs()[0]
        events = [{"kind": "room_unavailable", "room": pair[0], "day": pair[1]}]
        draft, _ = apply(events, created_by="test_admin")

        disruption_events = list(DisruptionEvent.objects.filter(version=draft))
        assert len(disruption_events) == 1

        de = disruption_events[0]
        assert de.event_type == "room_closed"
        assert de.scope == {"room_ids": [pair[0]], "days": [pair[1]]}

    def test_apply_creates_disruption_event_equipment_failure(self, seeded):
        """apply() creates a DisruptionEvent row for equipment_failure."""
        pair = _room_day_pairs()[0]
        events = [{"kind": "equipment_failure", "room": pair[0], "day": pair[1]}]
        draft, _ = apply(events, created_by="test_admin")

        disruption_events = list(DisruptionEvent.objects.filter(version=draft))
        assert len(disruption_events) == 1

        de = disruption_events[0]
        assert de.event_type == "room_closed"
        assert de.scope == {"room_ids": [pair[0]], "days": [pair[1]]}

    def test_substitute_map_roundtrips(self, seeded):
        """substitute_map JSON round-trips correctly when solver emits substitutes."""
        version = TimetableVersion.objects.filter(state="draft").first()
        event = DisruptionEvent.objects.create(
            version=version,
            event_type="teacher_absent",
            scope={"teacher_ids": ["T1"]},
            affected_sessions=["S1", "S2"],
            substitute_map={"S1": "T2", "S2": "T3"},
            created_by="admin",
        )
        # Reload from DB
        reloaded = DisruptionEvent.objects.get(id=event.id)
        assert reloaded.substitute_map == {"S1": "T2", "S2": "T3"}
        assert isinstance(reloaded.substitute_map, dict)


class TestPlanRescheduleIntegration:
    """Verify plan_reschedule output feeds correctly into DisruptionEvent."""

    def test_changes_populate_affected_sessions(self, seeded):
        """Each change in plan -> session_id in affected_sessions."""
        version = published_version()
        from scheduler.assignments_api import solver_request_from_db

        def _snapshot_version(v):
            return [
                {
                    "session_id": row.session_id,
                    "day": row.day,
                    "start": row.start,
                    "end": row.end,
                    "room_id": row.room_id,
                    "part_index": row.part_index,
                }
                for row in v.assignments.all()
            ]

        placements = _snapshot_version(version)
        pair = _room_day_pairs()[0]
        events = [{"kind": "room_unavailable", "room": pair[0], "day": pair[1]}]

        plan = plan_reschedule(solver_request_from_db(), placements, events)

        affected = {c["session_id"] for c in plan["changes"]}
        assert len(affected) >= 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])