"""P21 (A3) — flag-from-placement: prefill read-only, submit queues, guards."""
import pytest
from django.test import Client, override_settings
from django.urls import reverse

from scheduler.models import ChangeRequest
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_version import TimetableVersion


@pytest.fixture
def client(db):
    version = TimetableVersion.objects.create(semester="FB-TEST", department="FB", state="draft")
    Assignment.objects.create(version=version, session_id="FB-S1", day=1, start="09:00", end="10:30",
                              room_id="FB-R1")
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")  # D2 guard: rows first
    yield Client()
    # pytest-django rolls back the transaction; a bulk delete of a published
    # version would now (correctly) trip the D2 model guard, so no manual
    # teardown of versions here.
    ChangeRequest.objects.filter(teacher__startswith="FB-T").delete()


def _flag_url():
    return reverse("ui:request_new") + "?session=FB-S1&day=1&start=09:00&room=FB-R1&teacher=FB-T1&duration=90"


def _payload(**over):
    form = {"session": "FB-S1", "day": "1", "start": "09:00", "room": "FB-R1", "teacher": "FB-T1",
            "duration": "90", "reason": "clash_suspect", "comment": "looks tight"}
    form.update(over)
    return form


def test_prefill_renders_row_values_and_writes_nothing(client):
    body = client.get(_flag_url()).content.decode()
    assert "FB-S1" in body and "09:00" in body and "FB-R1" in body and "FB-T1" in body
    assert 'name="comment"' in body and "Suspected clash" in body  # empty comment + reason select
    assert not ChangeRequest.objects.filter(teacher="FB-T1").exists()  # GET prefill is read-only


def test_submit_lands_in_queue_with_reason_and_touches_nothing_else(client):
    before = Assignment.objects.count()
    response = client.post(reverse("ui:request_create"), _payload())
    assert response.status_code == 302 and response["Location"].endswith(reverse("ui:requests"))
    change = ChangeRequest.objects.get(teacher="FB-T1")
    try:
        assert change.status == "pending"  # pending IS the queue (no "queued" status in CR_STATUS)
        assert "clash_suspect" in change.reason and "looks tight" in change.reason and "FB-S1" in change.reason
        assert (change.proposed_day, change.proposed_start,
                change.proposed_duration, change.proposed_room) == (1, "09:00", 90, "FB-R1")
        assert Assignment.objects.count() == before  # zero-edit: placements untouched
        assert AuditLog.objects.filter(action="create", entity="ChangeRequest",
                                       entity_id=str(change.pk)).exists()
    finally:
        change.delete()


def test_submit_without_teacher_queues_nothing(client):
    response = client.post(reverse("ui:request_create"), _payload(teacher=""))
    assert response.status_code == 200 and "not queued" in response.content.decode()
    assert not ChangeRequest.objects.filter(reason__contains="FB-S1").exists()


def test_get_on_create_is_405(client):
    assert client.get(reverse("ui:request_create")).status_code == 405


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_login_gate_redirects_anonymous_flag_calls(client):
    assert client.get(reverse("ui:request_new")).status_code == 302
    response = client.post(reverse("ui:request_create"), _payload())
    assert response.status_code == 302 and reverse("login") in response["Location"]
    assert not ChangeRequest.objects.filter(teacher="FB-T1").exists()


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_teacher_reaches_the_flag_form_through_the_login_gate(client, django_user_model):
    """L-7: the role gate blocked every POST outside its allow-list, so the one
    write a teacher IS allowed to make — filing a request — was a 403 in prod.

    The file is still pinned to the caller's own name, never the posted one.
    """
    from django.contrib.auth.models import Group
    from scheduler.models_version import AppUser

    group, _ = Group.objects.get_or_create(name="teacher")
    user = django_user_model.objects.create_user("fb-teacher", password="Fb-Teacher-2026!")
    user.groups.add(group)
    AppUser.objects.create(user=user, name="FB-OWNER", role="teacher", department="FB")
    client.force_login(user)
    response = client.post(reverse("ui:request_create"), _payload(teacher="FB-T1"))
    assert response.status_code == 302
    change = ChangeRequest.objects.get(reason__contains="FB-S1")
    try:
        assert change.teacher == "FB-OWNER"
    finally:
        change.delete()
