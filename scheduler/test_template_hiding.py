"""P43 (A3) — template-level hiding of write controls for the teacher role.

Display-layer only (defense in depth, not the security boundary):
SecurityMiddleware already 403s teacher POSTs; these tests pin that the
buttons never render for teachers while admins still see them.

The queue row in the `clients` fixture belongs to the teacher client on purpose.
`_visible_requests` filters through the fail-closed read gate
`AppUser.can_view_request`, so a row owned by a DIFFERENT teacher is now
correctly hidden — which would leave the read-only assertions below vacuous
(they would pass against an empty queue). scheduler/test_dept_authz.py owns the
denial matrix; this file only owns what a teacher may still SEE once their own
row is on screen.
"""

import pytest

from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from scheduler.models import ChangeRequest
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db


@pytest.fixture
def clients():
    teacher = User.objects.create(username="TH-teacher")  # non-staff, no groups = teacher
    admin = User.objects.create(username="TH-admin", is_staff=True, is_superuser=True)
    TimetableVersion.objects.create(semester="TH-TEST", department="TH", state="draft")
    TimetableVersion.objects.create(semester="TH-TEST2", department="TH", state="published")
    # This teacher's OWN request, so the queue is non-empty for them.
    # It used to be filed under "TH-T1" — a different teacher — which pinned a
    # cross-teacher leak: AppUser.can_view_request now denies it (fail-closed,
    # wired into requests_page), so the row is correctly hidden and every
    # "content stays readable" assertion below became vacuous against an empty
    # table. `reason` is the row's own marker, so asserting on it proves the ROW
    # rendered rather than the username that the sidebar prints unconditionally.
    ChangeRequest.objects.create(teacher="TH-teacher", proposed_day=1, proposed_start="09:00",
                                 proposed_duration=60, reason="TH-own-row", status="pending")
    teacher_client, admin_client = Client(), Client()
    teacher_client.force_login(teacher)
    admin_client.force_login(admin)
    return teacher_client, admin_client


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
    # The teacher's own row is still listed: hiding the Approve/Reject buttons
    # must not have gutted the page. A row belonging to another teacher is now
    # correctly denied by AppUser.can_view_request and must NOT appear here —
    # see scheduler/test_dept_authz.py for the denial matrix.
    assert "TH-own-row" in _body(teacher, "ui:requests")  # queue rows stay readable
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
