"""B4 — the Pareto proposal panel on the draft editor.

Every named profile plus the draft's own weights, solved from scratch on the
same request, reduced to the non-dominated frontier. Read-only: nothing is
stored, the draft's rows are untouched, and the runtime weight dict is left
exactly as it was found. Applying a profile rides the existing audited
weights endpoint.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from scheduler import services
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion
from solver.soft import runtime_weights

pytestmark = pytest.mark.django_db

PREFIX = "B4-"
DEPT = PREFIX + "DEPT"


def _writer(username):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="hod")[0])
    user.is_staff = True
    user.save()
    AppUser.objects.create(name=username, role="hod", user=user, department=DEPT)
    return user


def _teacher(username):
    user = User.objects.create_user(username, password="x")
    AppUser.objects.create(name=username, role="teacher", user=user, department=DEPT)
    return user


@pytest.fixture
def draft_world():
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Section.objects.get_or_create(code=PREFIX + "A", semester=PREFIX + "SEM",
                                  defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": PREFIX + "Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One", "dept": DEPT})
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                              department=DEPT, state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    return version


def test_pareto_rows_cover_profiles_and_the_stored_draft(draft_world):
    version = draft_world
    data = services.pareto_proposals(version)
    names = [row["name"] for row in data["rows"]]
    assert names[0] == "current"
    assert "draft (as stored)" in names
    for preset in services.SOLVER_PROFILES:
        assert preset in names
    for row in data["rows"]:
        assert isinstance(row["placed"], int)
        assert isinstance(row["conflicts"], int)
        assert isinstance(row["score"], int)


def test_pareto_is_read_only_and_restores_the_weight_dict(draft_world):
    version = draft_world
    version.weights = {"gap_strength": 2.0}
    version.save(update_fields=["weights"])
    before = runtime_weights()
    services.pareto_proposals(version)
    assert runtime_weights() == before
    version.refresh_from_db()
    assert version.assignments.count() == 1  # draft rows untouched
    assert version.weights == {"gap_strength": 2.0}


def test_pareto_current_row_uses_the_stored_weights(draft_world):
    version = draft_world
    version.weights = {"gap_strength": 2.0}
    version.save(update_fields=["weights"])
    data = services.pareto_proposals(version)
    current = next(row for row in data["rows"] if row["name"] == "current")
    assert current["weights"] == {"gap_strength": 2.0}


def test_pareto_audits_the_expensive_read(draft_world):
    version = draft_world
    services.pareto_proposals(version)
    assert AuditLog.objects.filter(action="pareto_proposals",
                                   entity_id=str(version.pk)).exists()


def test_pareto_refuses_published_versions(draft_world):
    version = draft_world
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    version.refresh_from_db()
    with pytest.raises(services.DomainError):
        services.pareto_proposals(version)


# --- the endpoint ---------------------------------------------------------------

def _client_as(user):
    client = Client()
    client.force_login(user)
    return client


def test_writer_post_returns_the_frontier_panel(draft_world):
    version = draft_world
    writer = _writer(PREFIX + "hod")
    response = _client_as(writer).post(reverse("ui:draft_pareto", args=[version.pk]))
    assert response.status_code == 200
    body = response.content.decode()
    assert "current" in body and "draft (as stored)" in body
    assert "compact_teacher_day" in body
    assert reverse("ui:draft_weights", args=[version.pk]) in body  # apply buttons


def test_teacher_post_is_refused(draft_world):
    version = draft_world
    teacher = _teacher(PREFIX + "teach")
    response = _client_as(teacher).post(reverse("ui:draft_pareto", args=[version.pk]))
    assert response.status_code == 403


def test_get_is_refused(draft_world):
    version = draft_world
    writer = _writer(PREFIX + "hod2")
    assert _client_as(writer).get(reverse("ui:draft_pareto", args=[version.pk])).status_code == 405


def test_apply_button_rides_the_audited_weights_endpoint(draft_world):
    version = draft_world
    writer = _writer(PREFIX + "hod3")
    response = _client_as(writer).post(reverse("ui:draft_weights", args=[version.pk]),
                                       {"profile": "compact_teacher_day"})
    assert response.status_code == 200
    version.refresh_from_db()
    assert version.weights == services.SOLVER_PROFILES["compact_teacher_day"]
