"""The scoped publish as an operator reaches it: a second action on /publish/.

The service tests (`test_department_publish.py`) prove the planning. These
prove the request path: the flag reaches the service, the page offers the
action, and the whole-term publish is still the default.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from scheduler.models import Session
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.publish_scope import owns

pytestmark = pytest.mark.django_db

TERM = "UI-SPLIT"


@pytest.fixture
def world():
    call_command("seed_department", "--dept", "all")
    user = User.objects.create_user("split-admin", password="x")
    user.groups.add(Group.objects.get_or_create(name="hod")[0])
    AppUser.objects.create(user=user, name="split-admin", role="hod", department="CSE")
    client = Client()
    client.force_login(user)
    return client, dict(Section.objects.values_list("code", "department"))


def _draft(department="CSE"):
    return TimetableVersion.objects.create(semester=TERM, department=department, state="draft")


def test_the_page_offers_both_actions(world):
    client, _ = world
    _draft()
    body = client.get(reverse("ui:publish_page")).content.decode()
    assert "Publish dept only" in body and "department_scoped" in body
    assert "}}{{ item.publish_key }}-dept" not in body, "each action needs its own key"
    assert "-dept\"" in body


def test_the_flag_reaches_the_service_and_scopes_the_snapshot(world):
    client, section_depts = world
    draft = _draft()
    response = client.post(reverse("ui:publish", args=[draft.pk]), {"department_scoped": "1"})
    assert response.status_code == 204
    draft.refresh_from_db()
    assert draft.state == "published"
    assert draft.assignments.exists(), "the scoped publish placed nothing"
    for row in draft.assignments.all():
        session = Session.objects.get(code=row.session_id)
        assert owns({"id": session.code, "section_ids": session.section_ids,
                     "dept": session.dept}, "CSE", section_depts), row.session_id
    assert draft.assignments.count() < Session.objects.count()


def test_without_the_flag_the_whole_term_is_solved(world):
    client, _ = world
    draft = _draft()
    response = client.post(reverse("ui:publish", args=[draft.pk]))
    assert response.status_code == 204
    draft.refresh_from_db()
    assert draft.assignments.count() == Session.objects.count()
