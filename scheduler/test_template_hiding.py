"""P43 (A3) — template-level hiding of write controls for the teacher role.

Display-layer only (defense in depth, not the security boundary):
SecurityMiddleware already 403s teacher POSTs; these tests pin that the
buttons never render for teachers while admins still see them.
"""
import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth.models import User  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402

from scheduler.models import ChangeRequest  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402


@pytest.fixture(scope="module")
def clients():
    call_command("migrate", verbosity=0)
    teacher = User.objects.create(username="TH-teacher")  # non-staff, no groups = teacher
    admin = User.objects.create(username="TH-admin", is_staff=True, is_superuser=True)
    draft = TimetableVersion.objects.create(semester="TH-TEST", department="TH", state="draft")
    published = TimetableVersion.objects.create(semester="TH-TEST2", department="TH", state="published")
    change = ChangeRequest.objects.create(teacher="TH-T1", proposed_day=1, proposed_start="09:00",
                                          proposed_duration=60, reason="TH", status="pending")
    teacher_client, admin_client = Client(), Client()
    teacher_client.force_login(teacher)
    admin_client.force_login(admin)
    yield teacher_client, admin_client
    change.delete()
    TimetableVersion.objects.filter(pk__in=(draft.pk, published.pk)).delete()
    User.objects.filter(username__in=("TH-teacher", "TH-admin")).delete()


def _body(client, name):
    response = client.get(reverse(name))
    assert response.status_code == 200, name
    return response.content.decode()


def test_teacher_sees_zero_write_controls(clients):
    teacher, _ = clients
    publish = _body(teacher, "ui:publish_page")
    assert ">Publish</button>" not in publish and ">Archive</button>" not in publish
    assert "Preview changes" not in _body(teacher, "ui:reschedule_page")
    queue = _body(teacher, "ui:requests")
    assert ">Approve</button>" not in queue and ">Reject</button>" not in queue
    assert "New request" not in queue
    imports = _body(teacher, "ui:import_page")
    assert "Preview rooms" not in imports and "Preview sessions" not in imports


def test_teacher_keeps_readonly_content(clients):
    teacher, _ = clients
    assert "TH-T1" in _body(teacher, "ui:requests")  # queue rows stay readable
    assert "Draft → Published" in _body(teacher, "ui:publish_page")
    assert "Bulk Import" in _body(teacher, "ui:import_page")
    assert "TH-teacher" in _body(teacher, "ui:requests")  # sidebar role card stays


def test_admin_keeps_all_write_controls(clients):
    _, admin = clients
    publish = _body(admin, "ui:publish_page")
    assert ">Publish</button>" in publish and ">Archive</button>" in publish
    assert "Preview changes" in _body(admin, "ui:reschedule_page")
    queue = _body(admin, "ui:requests")
    assert ">Approve</button>" in queue and ">Reject</button>" in queue and "New request" in queue
    imports = _body(admin, "ui:import_page")
    assert "Preview rooms" in imports and "Preview sessions" in imports
