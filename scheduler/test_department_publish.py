"""Per-department publish (2026-10-30): the split must not double-book.

The 2026-10-23 note recorded the failure this feature exists to solve: solving
departments separately and merging gave ~40 room / ~17 teacher double-bookings
on the 3-department instance, and placed cross-department merged sessions
twice. These tests publish department by department and then scan the UNION of
the published snapshots with code that reads the stored rows, never the
solver's own verdict.

The scan counts only the sessions a snapshot OWNS (`publish_scope.owns`): a
legacy whole-institution snapshot beside a scoped one legitimately holds other
departments' rows, which is why the split's own snapshots are the ones under
test and a fresh semester keeps the baseline clean.
"""
from __future__ import annotations

import pytest
from django.core.management import call_command

from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion
from scheduler.publish_scope import owns
from scheduler.services import DomainError, publish_version, validate_draft

SEM = "SPLIT-2026"
DEPTS = ("CSE", "ECE", "MECH")

pytestmark = pytest.mark.django_db


@pytest.fixture
def seeded():
    call_command("seed_department", "--dept", "all")
    return dict(Section.objects.values_list("code", "department"))


def _draft(department):
    return TimetableVersion.objects.create(semester=SEM, department=department)


def _publish_scoped(department):
    version = _draft(department)
    published, placed, conflicts, how = publish_version(version.pk, department_scoped=True)
    return published, placed, conflicts, how


def _owned_rows(section_depts):
    """(department, row, session) for every row a published snapshot owns."""
    sessions = {session.code: session for session in Session.objects.all()}
    rows = []
    for version in TimetableVersion.objects.filter(state="published"):
        for row in version.assignments.all():
            session = sessions[row.session_id]
            if owns({"id": session.code, "section_ids": session.section_ids,
                     "dept": session.dept}, version.department, section_depts):
                rows.append((version.department, row, session))
    return rows


def _clashes(rows):
    """Hard double-bookings across the union, found without asking the solver."""
    busy: dict = {}
    for department, row, session in rows:
        teacher = row.substitute_teacher or session.teacher
        keys = [("room", row.room_id)]
        if teacher:
            keys.append(("teacher", teacher))
        keys.extend(("section", code) for code in sorted(set(session.section_ids or [])))
        for kind, key in keys:
            busy.setdefault((kind, key, row.day), []).append((row.start, row.end, department))
    found = []
    for (kind, key, day), spans in busy.items():
        spans.sort()
        furthest = spans[0]
        for start, end, department in spans[1:]:
            if start < furthest[1]:
                found.append(f"{kind} {key} day {day}: {furthest[2]} {furthest[0]}-{furthest[1]} "
                             f"vs {department} {start}-{end}")
            if end > furthest[1]:
                furthest = (start, end, department)
    return found


def test_departments_publish_one_at_a_time_without_colliding(seeded):
    """The whole point: three scoped publishes, zero clashes in the union."""
    results = [(dept, _publish_scoped(dept)) for dept in DEPTS]
    for dept, (_version, placed, _conflicts, how) in results:
        assert placed > 0, f"{dept} placed nothing"
        assert dept in how and "fixed slot" in how
    rows = _owned_rows(seeded)
    assert rows, "the union of the published snapshots is empty"
    assert _clashes(rows) == []


def test_every_session_lands_in_exactly_one_snapshot(seeded):
    """A cross-department merged session has one owner, so it is placed once —
    the defect that made merged sessions appear twice in the split."""
    sessions = {session.code: session for session in Session.objects.all()}
    for dept in DEPTS:
        _publish_scoped(dept)
    placements: dict = {}
    for version in TimetableVersion.objects.filter(state="published"):
        for row in version.assignments.all():
            placements.setdefault(row.session_id, []).append(version.department)
    duplicated = {code: depts for code, depts in placements.items() if len(depts) > 1}
    assert duplicated == {}
    for code, session in sessions.items():
        expected = min({seeded[code_] for code_ in (session.section_ids or []) if code_ in seeded}
                       or {session.dept} - {None})
        if expected:
            assert placements.get(code) == [expected], f"{code} belongs to {expected}"


def test_a_snapshot_holds_only_its_own_sessions(seeded):
    for dept in DEPTS:
        version, _placed, _conflicts, _how = _publish_scoped(dept)
        for row in version.assignments.all():
            session = Session.objects.get(code=row.session_id)
            assert owns({"id": session.code, "section_ids": session.section_ids,
                         "dept": session.dept}, dept, seeded)


def test_a_clash_with_a_neighbour_snapshot_is_refused(seeded):
    """Validation sees the neighbours: a repaired draft that lands on a live
    room/time must not publish, even though its own rows are internally clean."""
    published, _placed, _conflicts, _how = _publish_scoped("CSE")
    occupied = published.assignments.first()
    assert occupied is not None
    ece = _draft("ECE")
    victim = next(session for session in Session.objects.all()
                  if owns({"id": session.code, "section_ids": session.section_ids,
                           "dept": session.dept}, "ECE", seeded))
    Assignment.objects.create(version=ece, session_id=victim.code, day=occupied.day,
                              start=occupied.start, end=occupied.end,
                              room_id=occupied.room_id)
    with pytest.raises(DomainError) as refused:
        publish_version(ece.pk, department_scoped=True)
    assert "double-booked" in str(refused.value)


def test_a_department_that_owns_nothing_is_refused(seeded):
    ghost = _draft("GHOST")
    with pytest.raises(DomainError) as refused:
        publish_version(ghost.pk, department_scoped=True)
    assert "owns no sessions" in str(refused.value)


def test_whole_term_publish_is_unchanged(seeded):
    """The default path still solves the whole DB into one snapshot."""
    version = _draft("CSE")
    published, placed, _conflicts, how = publish_version(version.pk)
    assert how == "solved from current data"
    assert placed == Session.objects.count()
    assert published.assignments.count() == Session.objects.count()
    assert validate_draft(published)["hard"] == []


def _tight_world():
    """Two departments, ONE shared room, one session each: every solve wants
    the same room at the same first slot, so the split has nowhere to hide."""
    from scheduler.models import Room

    Room.objects.create(code="TIGHT-ROOM", capacity=200, type="theory", home_dept="CSE")
    for code, dept in (("TIGHT-CSE", "CSE"), ("TIGHT-ECE", "ECE")):
        Section.objects.create(code=code, semester="TIGHT-SEM", department=dept)
        Session.objects.create(code=f"S-{code}", course="Tight Course", duration_min=60,
                               combined_strength=20, section_ids=[code],
                               teacher=f"Prof {dept}")
    return dict(Section.objects.values_list("code", "department"))


def test_the_scan_would_have_caught_the_old_failure():
    """Negative control: solving the two departments separately WITHOUT
    neighbour reservations puts both sessions in the one room at the same
    time. If this control ever comes back clean, the acceptance test above
    proves nothing."""
    from scheduler.assignments_api import solve_and_store

    section_depts = _tight_world()
    for dept in ("CSE", "ECE"):
        version = _draft(dept)
        owned = {session.code for session in Session.objects.all()
                 if owns({"id": session.code, "section_ids": session.section_ids,
                          "dept": session.dept}, dept, section_depts)}
        solve_and_store(version, dept, target_session_ids=owned)
        TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    clashes = _clashes(_owned_rows(section_depts))
    assert any(clash.startswith("room TIGHT-ROOM") for clash in clashes), clashes


def test_the_split_resolves_that_exact_world_instead():
    """Same world, through the feature: the second department plans around the
    first's live row, so the shared room is never double-booked."""
    from scheduler.models import Room

    section_depts = _tight_world()
    _cse, _placed, _conflicts, _how = _publish_scoped("CSE")
    _ece, placed, _conflicts, _how = _publish_scoped("ECE")
    assert placed == 1, "the second department still gets placed, just elsewhere"
    assert _clashes(_owned_rows(section_depts)) == []
    assert Room.objects.filter(code="TIGHT-ROOM").count() == 1


def test_rooms_stay_shared_across_departments(seeded):
    """Rooms are cross-faculty by domain rule: the split must not scope them."""
    assert Room.objects.count() > 0
    for dept in DEPTS:
        _publish_scoped(dept)
    used = {row.room_id for _dept, row, _session in _owned_rows(seeded)}
    homes = set(Room.objects.filter(code__in=used).values_list("home_dept", flat=True))
    assert len(homes) > 1, "a split publish that pins each department to its own rooms is wrong"
