"""P30 — incremental draft refresh + (semester, department) picker scoping."""
from __future__ import annotations

import pytest

from django.core.management import call_command

from scheduler.assignments_api import solve_and_store, solver_request_from_db
from scheduler.models_assignments import Assignment
from scheduler.models_version import TimetableVersion
from scheduler.reschedule_api import published_version
from scheduler.views_ui import _saved_assignments

SEM = "2026-ODD"

pytestmark = pytest.mark.django_db


@pytest.fixture
def seeded():
    """A data seeder, not a migration, so it stays: pytest-django owns the schema."""
    call_command("seed_mock")


@pytest.fixture
def draft():
    return TimetableVersion.objects.create(semester=SEM, department="CSE", state="draft")


@pytest.fixture
def mech_published():
    return TimetableVersion.objects.create(semester=SEM, department="MECH", state="published")


def _rows(version, ids=None):
    qs = Assignment.objects.filter(version=version)
    if ids is not None:
        qs = qs.filter(session_id__in=ids)
    return sorted((a.session_id, a.day, a.start, a.end, a.room_id) for a in qs)


def test_scoped_refresh_replaces_only_dept_rows(seeded, draft):
    solve_and_store(draft)
    cse_ids = {s["id"] for s in solver_request_from_db("CSE")["sessions"]}
    mech_ids = {s["id"] for s in solver_request_from_db("MECH")["sessions"]}
    mech_before = _rows(draft, mech_ids)
    assert mech_before and _rows(draft, cse_ids)
    Assignment.objects.filter(version=draft, session_id__in=cse_ids).delete()
    assert not _rows(draft, cse_ids), "CSE rows cleared for the refresh"
    solve_and_store(draft, "CSE")
    assert _rows(draft, mech_ids) == mech_before, "other dept's rows must be preserved"
    assert _rows(draft, cse_ids), "refreshed dept's rows must be restored"


def test_default_none_is_todays_behavior(seeded, draft):
    v2 = TimetableVersion.objects.create(semester=SEM, department="CSE", state="draft")
    try:
        solve_and_store(draft)
        solve_and_store(v2, None)
        assert _rows(draft) == _rows(v2)
    finally:
        v2.delete()


def test_published_version_never_mutated(seeded):
    published = TimetableVersion.objects.filter(semester=SEM, department="CSE", state="published").order_by("-id").first()
    before = _rows(published)
    with pytest.raises(ValueError):
        solve_and_store(published, "CSE")
    with pytest.raises(ValueError):
        solve_and_store(published)
    assert _rows(published) == before


def test_picker_scoping_returns_right_dept(seeded, mech_published):
    assert published_version(SEM, "CSE").department == "CSE"
    assert published_version(SEM, "MECH") == mech_published
    assert published_version(SEM, "GHOST") is None
    label, rows = _saved_assignments(SEM, "CSE")
    assert label == f"{SEM}/CSE" and rows
    assert _saved_assignments(SEM, "MECH") == (f"{SEM}/MECH", [])


def test_unscoped_fallback_still_works(seeded):
    latest = TimetableVersion.objects.filter(state="published").order_by("-id").first()
    assert published_version() == published_version(None, None) == latest
    label, rows = _saved_assignments()
    assert label == f"{SEM}/CSE" and rows
    assert _saved_assignments() == _saved_assignments(None, None)

def test_scoped_refresh_honours_supplied_fixed_slots(seeded, draft):
    """A supplied reservation is honoured by the engine: an occupied
    room/time is never handed to a targeted session. This is the claim the
    2026-10-23 handoff left untested ("read from the code, not tested")."""
    solve_and_store(draft)
    cse_ids = {s["id"] for s in solver_request_from_db("CSE")["sessions"]}
    row = Assignment.objects.filter(version=draft, session_id__in=cse_ids).first()
    assert row is not None
    taken = (row.day, row.start, row.end, row.room_id)
    victim = row.session_id
    Assignment.objects.filter(version=draft, session_id__in=cse_ids).delete()
    fixed = [{"day": row.day, "start": row.start, "end": row.end, "room_id": row.room_id,
              "teacher_id": None, "section_ids": []}]
    solve_and_store(draft, "CSE", fixed_assignments=fixed)
    placed = list(Assignment.objects.filter(version=draft, session_id=victim))
    assert placed, "the session is still placed somewhere"
    assert taken not in [(a.day, a.start, a.end, a.room_id) for a in placed], \
        "the reserved slot must not be handed back to a targeted session"


def test_target_session_ids_narrows_the_solve(seeded, draft):
    """An explicit target set replaces the scope-derived one (split publish)."""
    solve_and_store(draft)
    cse_ids = {s["id"] for s in solver_request_from_db("CSE")["sessions"]}
    mech_ids = {s["id"] for s in solver_request_from_db("MECH")["sessions"]}
    only = sorted(cse_ids)[0]
    Assignment.objects.filter(version=draft, session_id__in=cse_ids).delete()
    solve_and_store(draft, "CSE", target_session_ids={only})
    assert {a.session_id for a in Assignment.objects.filter(version=draft)} == mech_ids | {only}
