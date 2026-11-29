"""UI session 2 pins: what a person sees after the Session-2 chunks.

Rendered HTML through the test Client, like test_ui_session1.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from scheduler.models_version import AppUser

pytestmark = pytest.mark.django_db

PASSWORD = "S2-Login-2026!"


@pytest.fixture(autouse=True)
def seeded(db):
    call_command("seed_mock", verbosity=0)


def _login(username, next_url=None):
    data = {"username": username, "password": PASSWORD}
    if next_url is not None:
        data["next"] = next_url
    return Client().post("/accounts/login/", data)


# --- chunk 1: role-based landing ---------------------------------------------

def _student():
    from scheduler.models import Student

    return Student.objects.create(erp_id="E-S2", roll_number="R-S2", name="S2 Student",
                                  department="CSE", semester="Fall 2026", year=2)


def test_admin_login_lands_on_the_dashboard():
    User.objects.create_superuser("s2-admin", password=PASSWORD)
    response = _login("s2-admin", "/")
    assert response.status_code == 302 and response.url == reverse("ui:dashboard") == "/"


def test_hod_login_lands_on_the_dashboard():
    user = User.objects.create_user("s2-hod", password=PASSWORD)
    user.groups.add(Group.objects.get_or_create(name="hod")[0])
    response = _login("s2-hod")
    assert response.status_code == 302 and response.url == reverse("ui:dashboard")


def test_teacher_login_lands_on_my_week():
    User.objects.create_user("s2-teacher", password=PASSWORD)
    for next_url in (None, "/"):          # the form posts next="/" by default
        response = _login("s2-teacher", next_url)
        assert response.status_code == 302 and response.url == reverse("ui:my_timetable") == "/my/"


def test_linked_student_login_lands_on_their_timetable():
    from scheduler.models_identity import StudentIdentityLink

    student = _student()
    user = User.objects.create_user("s2-student", password=PASSWORD)
    StudentIdentityLink.objects.create(user=user, student=student, status="approved")
    response = _login("s2-student")
    assert response.status_code == 302 and response.url == reverse("ui:student_own") == "/students/me/"


def test_pending_link_is_not_a_student_landing():
    from scheduler.models_identity import StudentIdentityLink

    student = _student()
    user = User.objects.create_user("s2-pending", password=PASSWORD)
    StudentIdentityLink.objects.create(user=user, student=student, status="pending")
    assert _login("s2-pending").url == reverse("ui:my_timetable")


def test_an_explicit_next_still_wins_over_the_landing():
    User.objects.create_user("s2-next", password=PASSWORD)
    response = _login("s2-next", reverse("ui:timetable_grid"))
    assert response.url == reverse("ui:timetable_grid")


def test_an_offsite_next_is_ignored_and_the_landing_applies():
    User.objects.create_user("s2-evil", password=PASSWORD)
    assert _login("s2-evil", "https://evil.example/").url == reverse("ui:my_timetable")


def test_teacher_can_still_open_the_dashboard_by_url():
    user = User.objects.create_user("s2-dash", password=PASSWORD)
    client = Client()
    client.force_login(user)
    assert client.get(reverse("ui:dashboard")).status_code == 200


# --- chunk 2: plain-language refusals ----------------------------------------

def test_reschedule_unresolved_list_leads_with_the_sentence_not_the_code():
    from django.template.loader import render_to_string

    plan = {"stats": {"changed": 0, "total": 3}, "changes": [],
            "conflicts": [{"code": "no_alternative_room", "session_id": "CS101",
                           "detail": "room R1 closed on Monday; no same-day alternative"}]}
    html = render_to_string("partials/reschedule_result.html", {"plan": plan, "change_rate": 0})
    assert "Room R1 closed on Monday" in html
    assert html.index("Room R1 closed on Monday") < html.index("no_alternative_room")
    assert 'class="reason-code"' in html
