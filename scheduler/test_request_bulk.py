"""Bulk triage on the request queue: approve/reject several pending rows at once.

The batch is a loop over the single-row service call, so the security shape must
stay identical: a caller who may not see a row skips it, and a row that is no
longer pending is skipped instead of re-decided (re-deciding would fan out a
second decision notification for the same request).
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from scheduler.models import ChangeRequest
from scheduler.models_version import AppUser

pytestmark = pytest.mark.django_db


def _admin(username="bulk-admin"):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    user.is_staff = True
    user.save()
    return user


def _teacher_user(username):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="teacher")[0])
    return user


def _request(teacher, status="pending", reason="bulk"):
    return ChangeRequest.objects.create(teacher=teacher, proposed_day=1,
                                        proposed_start="09:00", proposed_duration=60,
                                        proposed_room="R1", reason=reason, status=status)


def _grid(response):
    assert response.status_code == 200
    return response.content.decode()


def test_admin_approves_several_pending_requests_in_one_post():
    admin = _admin()
    a, b, c = _request("T-A"), _request("T-B"), _request("T-C")
    client = Client()
    client.force_login(admin)
    body = _grid(client.post(reverse("ui:requests_bulk"),
                             {"ids": [a.pk, b.pk], "decision": "approved"}))
    assert ChangeRequest.objects.get(pk=a.pk).status == "approved"
    assert ChangeRequest.objects.get(pk=b.pk).status == "approved"
    assert ChangeRequest.objects.get(pk=c.pk).status == "pending"
    assert "2 request(s) approved" in body


def test_bulk_reject_and_skip_rows_that_are_no_longer_pending():
    admin = _admin()
    pending, done = _request("T-D"), _request("T-E", status="approved")
    client = Client()
    client.force_login(admin)
    body = _grid(client.post(reverse("ui:requests_bulk"),
                             {"ids": [pending.pk, done.pk], "decision": "rejected"}))
    assert ChangeRequest.objects.get(pk=pending.pk).status == "rejected"
    # The already-approved row keeps its decision and does not get a second fan-out.
    assert ChangeRequest.objects.get(pk=done.pk).status == "approved"
    assert "1 skipped" in body


def test_bulk_ignores_junk_ids_without_aborting_the_batch():
    admin = _admin()
    row = _request("T-F")
    client = Client()
    client.force_login(admin)
    body = _grid(client.post(reverse("ui:requests_bulk"),
                             {"ids": ["not-a-number", str(row.pk)], "decision": "approved"}))
    assert ChangeRequest.objects.get(pk=row.pk).status == "approved"
    assert "1 skipped" in body


def test_bulk_requires_a_decision_and_a_selection():
    admin = _admin()
    row = _request("T-G")
    client = Client()
    client.force_login(admin)
    body = _grid(client.post(reverse("ui:requests_bulk"), {"ids": [row.pk], "decision": "maybe"}))
    assert "Choose approve or reject" in body
    assert ChangeRequest.objects.get(pk=row.pk).status == "pending"
    body = _grid(client.post(reverse("ui:requests_bulk"),
                             {"ids": [], "decision": "approved"}))
    assert "Select at least one request" in body


def test_teacher_cannot_bulk_decide_even_their_own_rows():
    teacher = _teacher_user("bulk-teacher")
    AppUser.objects.create(user=teacher, name="bulk-teacher", role="teacher", department="")
    row = _request("bulk-teacher")
    client = Client()
    client.force_login(teacher)
    response = client.post(reverse("ui:requests_bulk"),
                           {"ids": [row.pk], "decision": "approved"})
    assert response.status_code == 403
    assert ChangeRequest.objects.get(pk=row.pk).status == "pending"


def test_bulk_is_post_only():
    admin = _admin()
    client = Client()
    client.force_login(admin)
    response = client.get(reverse("ui:requests_bulk"))
    assert response.status_code == 405


def test_queue_renders_bulk_controls_for_writers_only():
    admin = _admin()
    teacher = _teacher_user("bulk-viewer")
    row = _request("bulk-viewer")
    admin_client = Client()
    admin_client.force_login(admin)
    body = admin_client.get(reverse("ui:requests")).content.decode()
    assert 'name="ids"' in body and f'value="{row.pk}"' in body
    assert "Approve selected" in body and "Reject selected" in body
    teacher_client = Client()
    teacher_client.force_login(teacher)
    body = teacher_client.get(reverse("ui:requests")).content.decode()
    assert "Approve selected" not in body
    assert 'name="ids"' not in body
