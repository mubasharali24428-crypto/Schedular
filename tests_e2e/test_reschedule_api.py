"""A1 S11-R3 — preview/apply against the published snapshot (decisions D1/D2).

Written A0-unblock inside A5's tests_e2e so the R3 API is covered from day one; A5
adopts and extends it into the full R5 e2e suite. Real SQLite via pytest-django:
`db` creates the test database and rolls every test back, so `seed_mock` runs per
test and the draft versions this file creates need no teardown of their own.
"""

from __future__ import annotations

import pytest

from django.core.management import call_command

from scheduler.models_version import TimetableVersion
from scheduler.reschedule_api import RescheduleError, apply, preview, published_version
from solver.types import ContractError

pytestmark = pytest.mark.django_db


@pytest.fixture()
def seeded():
    """seed_mock writes DATA. The `db` fixture rolls the transaction back, so the
    drafts `apply` creates below need no teardown."""
    call_command("seed_mock", verbosity=0)


def _snapshot(version):
    return [
        (row.session_id, row.day, row.start, row.end, row.room_id, row.part_index)
        for row in version.assignments.all()
    ]


def _room_day_pairs():
    pairs = sorted({(row.room_id, row.day) for row in published_version().assignments.all()})
    assert len(pairs) >= 2, "the seeded snapshot must cover at least two room-days"
    return pairs


def _event(pair):
    room, day = pair
    return {"kind": "room_unavailable", "room": room, "day": day}


def _drafts():
    return set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True))


def test_preview_repairs_without_writing_anything(seeded):
    version = published_version()
    drafts_before = _drafts()
    published_before = _snapshot(version)

    plan = preview([_event(_room_day_pairs()[0])])

    assert plan["stats"]["total"] == len(published_before)
    assert plan["stats"]["changed"] == len(plan["changes"]) >= 1
    assert _snapshot(version) == published_before, "preview must never write"
    assert _drafts() == drafts_before


def test_preview_is_deterministic_and_order_independent(seeded):
    first, second = _room_day_pairs()[:2]
    assert preview([_event(first)]) == preview([_event(first)])
    assert preview([_event(first), _event(second)]) == preview([_event(second), _event(first)])


def test_apply_creates_a_new_draft_and_never_touches_published(seeded):
    version = published_version()
    published_before = _snapshot(version)
    drafts_before = _drafts()

    draft, stats = apply([_event(_room_day_pairs()[0])])

    assert draft.state == "draft"
    assert draft.id not in drafts_before
    assert (draft.semester, draft.department) == (version.semester, version.department)
    assert _snapshot(version) == published_before, "published rows are immutable (D2)"
    assert published_version().id == version.id, "apply must never publish"
    assert stats["total"] == len(published_before)
    assert stats["changed"] >= 1
    assert 0 < draft.assignments.count() <= stats["total"]


def test_apply_is_deterministic_across_repeated_runs(seeded):
    event = _event(_room_day_pairs()[0])
    draft_a, stats_a = apply([event])
    draft_b, stats_b = apply([event])
    assert stats_a == stats_b
    assert _snapshot(draft_a) == _snapshot(draft_b)


def test_preview_without_published_raises(seeded):
    version = published_version()
    event = _event(_room_day_pairs()[0])
    TimetableVersion.objects.filter(id=version.id).update(state="archived")
    try:
        with pytest.raises(RescheduleError):
            preview([event])
    finally:
        TimetableVersion.objects.filter(id=version.id).update(state="published")


def test_malformed_events_surface_as_contract_errors(seeded):
    for event in (
        {"kind": "earthquake"},
        {"kind": "room_unavailable", "room": "GHOST", "day": 0},
        {"kind": "instructor_absent", "teacher": "GHOST", "day": 0, "allow_day_move": False},
        "not-a-dict",
    ):
        with pytest.raises(ContractError):
            preview([event])


def test_apply_extra_class_creates_a_backing_session_row(seeded):
    """An applied extra_class must not leave phantom assignment rows (no Session)."""
    from scheduler.models import Session
    from scheduler.assignments_api import solver_request_from_db
    from solver.gen import disruption

    event = disruption(23, solver_request_from_db(), "extra_class")
    code = event["session"]["id"]
    assert not Session.objects.filter(code=code).exists()

    draft, _ = apply([event])

    placed = draft.assignments.filter(session_id=code).exists()
    assert placed, "seed 23 extra_class must place on the seeded timetable"
    assert Session.objects.filter(code=code).exists()
    if placed:
        s = Session.objects.get(code=code)
        assert s.duration_min == event["session"]["duration_min"]
        assert not published_version().assignments.filter(session_id=code).exists()
