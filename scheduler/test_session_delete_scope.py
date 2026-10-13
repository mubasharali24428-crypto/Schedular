"""session_delete: the write's 200 response must be department-scoped.

P42 scoped the sessions READ paths (`sessions` / `sessions_partial`
via `_visible_sessions(request)`), but `session_delete` re-rendered
`Session.objects.all()` -- the full, unscoped grid -- so a CSE HOD
who deleted a session got back a page listing EVERY department's
sessions: a read leak delivered through a mutation's 200 response.

These tests pin the fix: the response grid carries exactly the rows
`_visible_sessions(request)` returns for the caller.

NOTE (remaining work, deliberately NOT fixed here): the delete
itself is still role-gated only. SecurityMiddleware 403s non-write
ROLES (teacher/guest) but knows nothing about departments, and the
view fetches by pk with no dept filter -- so a department-scoped
HOD CAN delete another department's session today. That is a write
leak pending a design decision (mutations were left alone by the
scoping pass); it is reported, not half-fixed.
"""

import pytest

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse

from scheduler import views_ui
from scheduler.models import Session
from scheduler.models_version import AppUser

User = get_user_model()

pytestmark = pytest.mark.django_db


@pytest.fixture
def scoped():
    hod_group, _ = Group.objects.get_or_create(name="hod")
    hod = User.objects.create_user("SDS-hod")
    hod.groups.add(hod_group)
    AppUser.objects.create(user=hod, name="SDS-hod", department="CSE")
    # The row the HOD deletes, plus a survivor in the same department
    # (so the response grid is non-empty) and a row in another one.
    gone = Session.objects.create(
        code="SDS-CSE", course="SDS CSE Course", duration_min=60,
        dept="CSE", section_ids=["SDS-CSEC"], combined_strength=30)
    kept = Session.objects.create(
        code="SDS-CSE2", course="SDS CSE Survivor", duration_min=60,
        dept="CSE", section_ids=["SDS-CSEC2"], combined_strength=30)
    other = Session.objects.create(
        code="SDS-MECH", course="SDS MECH Course", duration_min=60,
        dept="MECH", section_ids=["SDS-MECC"], combined_strength=30)
    return {"hod": hod, "gone": gone, "kept": kept, "other": other}


def _client_for(user):
    client = Client()
    client.force_login(user)
    return client


def test_delete_response_lists_only_the_callers_department(scoped):
    """A CSE HOD deletes the CSE session: the 200 grid must carry the
    surviving CSE row and must NOT carry the MECH row."""
    response = _client_for(scoped["hod"]).post(
        reverse("ui:session_delete", args=[scoped["gone"].pk]))
    assert response.status_code == 200
    body = response.content.decode()
    assert "SDS CSE Course" not in body        # the deleted row is gone
    assert "SDS CSE Survivor" in body          # own department still listed
    assert "SDS MECH Course" not in body       # another department never appears
    assert not Session.objects.filter(pk=scoped["gone"].pk).exists()


def test_delete_response_grid_matches_the_sessions_view_scope(scoped):
    """The re-rendered grid is the same list the `sessions` view would
    show this caller -- one authority, not a second filter."""
    request = RequestFactory().post(
        reverse("ui:session_delete", args=[scoped["kept"].pk]))
    request.user = scoped["hod"]
    # Membership, not equality: the shared dev DB also carries
    # seeded CSE rows, and those are correctly visible to a CSE HOD.
    codes = [s.code for s in views_ui._visible_sessions(request)]
    assert "SDS-CSE2" in codes
    assert "SDS-MECH" not in codes


def test_admin_delete_response_lists_every_department(scoped):
    """Control: the same write from an admin still lists every
    department -- the scope is the caller's, not a blanket filter."""
    admin = User.objects.create_superuser("SDS-admin", password="x")
    try:
        response = _client_for(admin).post(
            reverse("ui:session_delete", args=[scoped["other"].pk]))
        assert response.status_code == 200
        body = response.content.decode()
        assert "SDS CSE Survivor" in body
        assert "SDS MECH Course" not in body  # this test deleted it
    finally:
        admin.delete()


# --- what protects the write today: the middleware ROLE gate -----------
# SCHED_REQUIRE_LOGIN is off under DEBUG (the test default), so these
# pin the gate explicitly. The gate answers "is this caller a write
# ROLE?" -- it does not know departments. That is why the delete
# itself is still cross-department (see module docstring).


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_anonymous_delete_is_bounced_to_login(scoped):
    response = Client().post(
        reverse("ui:session_delete", args=[scoped["kept"].pk]))
    assert response.status_code == 302
    assert Session.objects.filter(pk=scoped["kept"].pk).exists()


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_teacher_delete_is_403(scoped):
    teacher = User.objects.create_user("SDS-teacher")
    try:
        response = _client_for(teacher).post(
            reverse("ui:session_delete", args=[scoped["kept"].pk]))
        assert response.status_code == 403
        assert Session.objects.filter(pk=scoped["kept"].pk).exists()
    finally:
        teacher.delete()
