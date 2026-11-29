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


# --- chunk 3: find a time beside a request ----------------------------------

def _published_block():
    from scheduler.models_version import TimetableVersion

    version = TimetableVersion.objects.filter(state="published").order_by("-id").first()
    if version is None or not version.assignments.exists():
        pytest.skip("seed_mock published nothing")
    return version, version.assignments.order_by("day", "start").first()


def _admin_client():
    user = User.objects.create_superuser("s2-fat", password=PASSWORD)
    client = Client()
    client.force_login(user)
    return client


def _flag_url(row, **extra):
    from urllib.parse import urlencode

    from scheduler.models import Session

    session = Session.objects.get(code=row.session_id)
    query = {"session": row.session_id, "day": row.day, "start": row.start, "room": row.room_id,
             "teacher": session.teacher, "duration": session.duration_min, **extra}
    return reverse("ui:request_new") + "?" + urlencode(query)


def test_flag_form_suggests_nearest_legal_slots_and_the_teachers_week():
    from scheduler.models_audit import AuditLog

    _version, row = _published_block()
    client = _admin_client()
    audits = AuditLog.objects.count()
    html = client.get(_flag_url(row)).content.decode()
    assert 'id="find-a-time"' in html and "Nearest legal slots" in html
    assert "Flagging" in html and "Asking to move" not in html
    assert 'aria-label="Suggested times"' in html
    assert html.count(reverse("ui:request_new") + "?") >= 1      # each slot is a GET prefill
    assert "wg-block" in html                                   # the teacher's week snippet
    # Free-text fields stay: suggestions sit beside the form, they do not replace it.
    assert 'name="comment"' in html and 'name="reason"' in html
    assert AuditLog.objects.count() == audits                   # read-only


def test_suggestions_are_legal_for_the_solver_and_never_the_current_slot():
    from scheduler.views_ui import _find_a_time

    _version, row = _published_block()
    user = User.objects.create_superuser("s2-fat2", password=PASSWORD)
    form = {"session": row.session_id, "day": str(row.day), "start": row.start, "room": row.room_id}
    data = _find_a_time(user, form)
    assert data is not None and data["slots"]
    for slot in data["slots"]:
        assert (slot["day"], slot["start"]) != (row.day, row.start)
        assert "cur_day=" in slot["href"] and f"session={row.session_id}" in slot["href"]
    days = [abs(slot["day"] - row.day) for slot in data["slots"]]
    assert days == sorted(days)                                 # nearest first


def test_picking_a_slot_fills_the_request_and_keeps_the_anchor():
    _version, row = _published_block()
    client = _admin_client()
    first = client.get(_flag_url(row)).content.decode()
    import re

    href = re.search(r'href="(/requests/new/\?[^"]+)"', first.split('id="find-a-time"')[1]).group(1)
    html = client.get(href.replace("&amp;", "&")).content.decode()
    assert 'aria-current="true"' in html                          # the chosen chip shows as chosen
    assert "is now" in html                                     # still anchored on the live block
    assert "Asking to move" in html


def test_no_session_means_no_suggestions_and_the_form_still_works():
    client = _admin_client()
    html = client.get(reverse("ui:request_new")).content.decode()
    assert 'id="find-a-time"' not in html and 'name="comment"' in html


def test_a_session_outside_the_callers_department_gets_no_suggestions():
    _version, row = _published_block()
    outsider = User.objects.create_user("s2-outsider", password=PASSWORD)
    outsider.groups.add(Group.objects.get_or_create(name="hod")[0])
    AppUser.objects.create(user=outsider, name="s2-outsider", role="hod", department="NOWHERE")
    client = Client()
    client.force_login(outsider)
    html = client.get(_flag_url(row)).content.decode()
    assert 'id="find-a-time"' not in html


# --- chunks 4–12 (Mac continuation) ----------------------------------------

def test_import_done_partial_offers_undo():
    from io import BytesIO

    from scheduler.models_version import TimetableVersion

    TimetableVersion.objects.filter(state="published").update(state="archived")
    user = User.objects.create_superuser("s2-import", password=PASSWORD)
    client = Client()
    client.force_login(user)
    raw = (
        b"room_id,erp_id,capacity,type,home_dept,windows\n"
        b"S2-R1,,40,theory,CSE,MOCK:all Mon 09:00-17:00\n"
    )
    preview = client.post(
        reverse("ui:import_preview", args=["rooms"]),
        {"csv": BytesIO(raw)},
    )
    html = preview.content.decode()
    token_start = html.index('name="token" value="') + len('name="token" value="')
    token = html[token_start:html.index('"', token_start)]
    done = client.post(
        reverse("ui:import_apply", args=["rooms"]),
        {"token": token},
        headers={"HX-Request": "true"},
    )
    assert done.status_code == 200, done.content[:200]
    body = done.content.decode()
    assert 'id="import-done"' in body and "Undo this import" in body


def test_long_work_spinner_markup_exists():
    user = User.objects.create_superuser("s2-spin", password=PASSWORD)
    client = Client()
    client.force_login(user)
    assert 'id="hx-spinner-text"' in client.get(reverse("ui:dashboard")).content.decode()


def test_palette_search_lists_rooms():
    user = User.objects.create_superuser("s2-pal", password=PASSWORD)
    client = Client()
    client.force_login(user)
    data = client.get(reverse("ui:palette_search"), {"q": "R1"}).json()
    assert len(data["items"]) >= 1


def test_sessions_page_has_filter_chips():
    user = User.objects.create_superuser("s2-filt", password=PASSWORD)
    client = Client()
    client.force_login(user)
    html = client.get(reverse("ui:sessions")).content.decode()
    assert 'class="filter-chip"' in html and "data-filter-dept" in html


def test_grid_page_has_filter_chips():
    user = User.objects.create_superuser("s2-gridf", password=PASSWORD)
    client = Client()
    client.force_login(user)
    html = client.get(reverse("ui:timetable_grid")).content.decode()
    assert 'class="filter-chip"' in html


def test_request_swap_form_uses_time_input():
    user = User.objects.create_superuser("s2-time", password=PASSWORD)
    client = Client()
    client.force_login(user)
    html = client.get(reverse("ui:requests")).content.decode()
    assert 'id="sw-start"' in html and 'type="time"' in html
