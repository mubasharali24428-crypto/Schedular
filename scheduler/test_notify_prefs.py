"""P46 (A3) — notification prefs page + wiring (locmem outbox, fail-safe)."""
import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth.models import User  # noqa: E402
from django.core import mail  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.urls import reverse  # noqa: E402

from scheduler.models import Room, Session  # noqa: E402
from scheduler.models_assignments import Assignment  # noqa: E402
from scheduler.models_audit import AuditLog  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402

LOCMEM = "django.core.mail.backends.locmem.EmailBackend"


def _outbox():
    mail.outbox = getattr(mail, "outbox", [])
    mail.outbox.clear()
    return mail.outbox


@pytest.fixture
def data():
    call_command("migrate", verbosity=0)
    user = User.objects.create_user("np-user", email="np-user@example.test")
    Room.objects.create(code="NP-R1", capacity=40, type="theory", home_dept="NP")
    Session.objects.create(code="NP-S1", course="NP-Algebra", duration_min=60,
                           section_ids=["NP-A"], combined_strength=20, teacher="np-teacher")
    draft = TimetableVersion.objects.create(semester="NP-TERM", department="NP", state="draft")
    Assignment.objects.create(version=draft, session_id="NP-S1", day=0,
                              start="11:00", end="12:00", room_id="NP-R1")
    client = Client()
    client.force_login(user)
    yield client, user, draft
    TimetableVersion.objects.filter(semester="NP-TERM").delete()
    Session.objects.filter(code="NP-S1").delete()
    Room.objects.filter(code="NP-R1").delete()
    User.objects.filter(username="np-user").delete()


def test_page_renders_toggles_and_email_form(data):
    response = data[0].get(reverse("ui:notifications"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "NOTIFY_ON_PUBLISH" in body and "NOTIFY_ON_REQUEST" in body and "NOTIFY_ON_REPAIR" in body
    assert 'name="email"' in body and "np-user@example.test" in body and "Send test email" in body


def test_email_update_saves(data):
    client, user, _ = data
    response = client.post(reverse("ui:notifications"), {"action": "email", "email": "new-np@example.test"})
    assert response.status_code == 302
    user.refresh_from_db()
    assert user.email == "new-np@example.test"


@override_settings(EMAIL_BACKEND=LOCMEM, EMAIL_HOST="smtp.np.test",
                   NOTIFY_ON_PUBLISH=False, NOTIFY_ON_REQUEST=False, NOTIFY_ON_REPAIR=False)
def test_toggles_off_no_send(data):
    client, _, draft = data
    outbox = _outbox()
    client.post(reverse("ui:publish", args=[draft.pk]))
    client.post(reverse("ui:reschedule_apply"), {"kind": "instructor_absent", "teacher": "np-teacher", "day": 0})
    client.post(reverse("ui:request_create"), {"teacher": "np-teacher", "day": "0", "start": "11:00", "reason": "other"})
    assert outbox == []


@override_settings(EMAIL_BACKEND=LOCMEM, EMAIL_HOST="smtp.np.test")
def test_toggle_on_sends_publish(data):
    client, _, draft = data
    outbox = _outbox()
    assert client.post(reverse("ui:publish", args=[draft.pk])).status_code == 204
    assert len(outbox) == 1 and outbox[0].to == ["np-user@example.test"]


@override_settings(EMAIL_BACKEND="no.such.Backend", EMAIL_HOST="smtp.np.test")
def test_send_failure_primary_succeeds(data):
    client, _, draft = data
    response = client.post(reverse("ui:publish", args=[draft.pk]))
    assert response.status_code == 204 and response["HX-Redirect"] == reverse("ui:publish_page")
    draft.refresh_from_db()
    assert draft.state == "published"
    assert AuditLog.objects.filter(action="notify_failed").exists()
