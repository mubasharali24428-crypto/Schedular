"""P42 — department-scoped ChangeRequest read gate (AppUser.can_view_request)."""
import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.contrib.auth.models import AnonymousUser, Group  # noqa: E402
from django.core.management import call_command  # noqa: E402

from scheduler.models import ChangeRequest  # noqa: E402
from scheduler.models_version import AppUser  # noqa: E402

User = get_user_model()


@pytest.fixture(scope="module")
def migrated():
    call_command("migrate", verbosity=0)
    hod_group, _ = Group.objects.get_or_create(name="hod")
    admin = User.objects.create_superuser("P42-admin", password="x")
    hod = User.objects.create_user("P42-hod")
    hod.groups.add(hod_group)
    AppUser.objects.create(user=hod, name="P42-hod", department="CSE")
    hod_empty = User.objects.create_user("P42-hod-empty")
    hod_empty.groups.add(hod_group)  # lazy profile keeps department=""
    t_linked = User.objects.create_user("P42-authA")
    AppUser.objects.create(user=t_linked, name="P42-teacherA", department="CSE")
    t_uname = User.objects.create_user("P42-teacherB")  # linked name differs
    prof = AppUser.for_user(t_uname)
    prof.name = "P42-other"
    prof.save()
    AppUser.objects.create(name="P42-mechT", department="MECH")  # unlinked row
    req_cse = ChangeRequest.objects.create(teacher="P42-teacherA")
    req_uname = ChangeRequest.objects.create(teacher="P42-teacherB")
    req_mech = ChangeRequest.objects.create(teacher="P42-mechT")
    yield {"admin": admin, "hod": hod, "hod_empty": hod_empty,
           "t_linked": t_linked, "t_uname": t_uname,
           "cse": req_cse, "uname": req_uname, "mech": req_mech}
    ChangeRequest.objects.filter(teacher__startswith="P42-").delete()
    AppUser.objects.filter(name__startswith="P42-").delete()
    User.objects.filter(username__startswith="P42-").delete()


def test_admin_sees_all(migrated):
    assert AppUser.can_view_request(migrated["admin"], migrated["cse"])
    assert AppUser.can_view_request(migrated["admin"], migrated["mech"])


def test_hod_sees_own_dept_only(migrated):
    assert AppUser.can_view_request(migrated["hod"], migrated["cse"])
    assert not AppUser.can_view_request(migrated["hod"], migrated["mech"])


def test_hod_empty_dept_sees_none(migrated):
    assert not AppUser.can_view_request(migrated["hod_empty"], migrated["cse"])
    assert not AppUser.can_view_request(migrated["hod_empty"], migrated["mech"])


def test_teacher_sees_own_requests(migrated):
    assert AppUser.can_view_request(migrated["t_linked"], migrated["cse"])
    assert AppUser.can_view_request(migrated["t_uname"], migrated["uname"])


def test_cross_dept_denied(migrated):
    assert not AppUser.can_view_request(migrated["t_linked"], migrated["mech"])
    assert not AppUser.can_view_request(migrated["t_uname"], migrated["cse"])
    assert not AppUser.can_view_request(migrated["t_linked"], None)


def test_anonymous_denied(migrated):
    assert not AppUser.can_view_request(None, migrated["cse"])
    assert not AppUser.can_view_request(AnonymousUser(), migrated["cse"])


def test_department_of_none_safe(migrated):
    assert AppUser.department_of(None) == ""
    assert AppUser.department_of(User(username="P42-ghost")) == ""
    assert AppUser.department_of(migrated["hod"]) == "CSE"
