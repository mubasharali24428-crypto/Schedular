"""R0.2 -- a Student row is personal data (name, e-mail, roll number, ERP id).

Readable only by an admin, an HOD of the student's own department, or the student
themself (their linked AppUser.erp_id == Student.erp_id). A teacher is NOT admitted by
department. Anyone else gets 404 -- a hidden row looks exactly like a missing one, the
same convention as the change-request queue (test_dept_authz) -- and an anonymous API
caller gets 401. Before R0.2, `/api/v1/students/<id>/` answered 200 to anyone, because
`/api/` is exempt from the session gate and the views did no check of their own.
"""
import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import Client, override_settings
from django.urls import reverse

from scheduler.models import Student
from scheduler.models_version import AppUser

User = get_user_model()

pytestmark = pytest.mark.django_db

VIEWERS = ["admin", "hod_cse", "hod_mech", "hod_nodept", "teacher_cse", "self_cse", "anonymous"]
VISIBLE = {("admin", "CSE"), ("admin", "MECH"), ("hod_cse", "CSE"), ("hod_mech", "MECH"),
           ("self_cse", "CSE")}


def _user(name, *, dept="", erp=None, hod=False, superuser=False):
    if superuser:  # no password: every test logs in with force_login, and hashing is slow
        return User.objects.create_superuser(name)
    user = User.objects.create_user(name)
    if hod:
        user.groups.add(Group.objects.get_or_create(name="hod")[0])
    AppUser.objects.create(user=user, name=name, department=dept, erp_id=erp)
    return user


def _student(dept, erp):
    return Student.objects.create(
        erp_id=erp, roll_number=f"R-{dept}", name=f"{dept} Student",
        email=f"{dept.lower()}@example.edu", department=dept, semester="Fall 2026", year=2)


@pytest.fixture
def world():
    return {
        "students": {"CSE": _student("CSE", "E-CSE"), "MECH": _student("MECH", "E-MECH")},
        "viewers": {
            "admin": _user("r02-admin", superuser=True),
            "hod_cse": _user("r02-hod-cse", dept="CSE", hod=True),
            "hod_mech": _user("r02-hod-mech", dept="MECH", hod=True),
            "hod_nodept": _user("r02-hod-none", hod=True),
            "teacher_cse": _user("r02-teacher", dept="CSE"),
            "self_cse": _user("r02-self", erp="E-CSE"),
            "anonymous": None,
        },
    }


def _client(user):
    client = Client()
    if user is not None:
        client.force_login(user)
    return client


def _api_urls(student):
    return [f"/api/v1/students/{student.id}/", f"/api/v1/students/{student.id}/courses/"]


def _ui_urls(student):
    return [reverse(f"ui:{name}", args=[student.id])
            for name in ("student_timetable", "student_courses", "student_share")]


@pytest.mark.parametrize("gate", [True, False], ids=["gate-on", "gate-off"])
@pytest.mark.parametrize("viewer", VIEWERS)
@pytest.mark.parametrize("dept", ["CSE", "MECH"])
def test_who_can_read_a_student(world, viewer, dept, gate):
    student = world["students"][dept]
    client = _client(world["viewers"][viewer])
    allowed = (viewer, dept) in VISIBLE
    with override_settings(SCHED_REQUIRE_LOGIN=gate):
        for url in _api_urls(student):
            response = client.get(url)
            expected = 401 if viewer == "anonymous" else 200 if allowed else 404
            assert response.status_code == expected, (viewer, dept, url)
        for url in _ui_urls(student):
            response = client.get(url)
            expected = 302 if viewer == "anonymous" else 200 if allowed else 404
            assert response.status_code == expected, (viewer, dept, url)
    if not allowed:  # nothing personal leaks into a refusal
        for url in _api_urls(student) + _ui_urls(student):
            body = client.get(url).content.decode()
            assert student.email not in body and student.roll_number not in body, url


def test_a_hidden_student_and_a_missing_one_look_the_same(world):
    client = _client(world["viewers"]["hod_cse"])
    hidden = client.get(f"/api/v1/students/{world['students']['MECH'].id}/")
    missing = client.get("/api/v1/students/999999/")
    assert (hidden.status_code, hidden.content) == (missing.status_code, missing.content)


def test_an_anonymous_caller_cannot_probe_which_ids_exist(world):
    client = _client(None)
    real = client.get(f"/api/v1/students/{world['students']['CSE'].id}/")
    missing = client.get("/api/v1/students/999999/")
    assert (real.status_code, real.content) == (missing.status_code, missing.content) == (401, b'{"success": false, "error": "Authentication required"}')


def test_the_student_list_stays_staff_only(world):
    assert _client(None).get("/api/v1/students/").status_code == 401
    assert _client(world["viewers"]["teacher_cse"]).get("/api/v1/students/").status_code == 403
    assert _client(world["viewers"]["hod_cse"]).get("/api/v1/students/").status_code == 403
    assert _client(world["viewers"]["admin"]).get("/api/v1/students/").status_code == 200


def test_can_view_student_fails_closed(world):
    student = world["students"]["CSE"]
    assert not AppUser.can_view_student(None, student)
    assert not AppUser.can_view_student(world["viewers"]["admin"], None)
    # blank ERP ids on both sides must never count as "the same person"
    blank = _student("BLANK", "")
    assert not AppUser.can_view_student(_user("r02-blank", erp=""), blank)
    assert not AppUser.can_view_student(_user("r02-null", erp=None), blank)
