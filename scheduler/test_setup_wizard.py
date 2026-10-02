"""P40 (A3) — first-run setup wizard: posture, admin creation, guards."""
import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.auth.models import User  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.urls import reverse  # noqa: E402

from scheduler.models_audit import AuditLog  # noqa: E402

PASSWORD = "C0rrect!Vault42"


@pytest.fixture()
def client():
    call_command("migrate", verbosity=0)
    assert not User.objects.filter(is_superuser=True).exists()  # wizard only runs pre-setup
    yield Client()
    User.objects.filter(username__startswith="WIZ-").delete()


def test_get_renders_steps_and_posture_without_secret_value(client):
    body = client.get(reverse("ui:setup_wizard")).content.decode()
    assert "Step 1" in body and "Step 2" in body and "Step 3" in body
    assert "DEBUG" in body and "Secret key" in body and "Allowed hosts" in body
    assert 'name="password1"' in body  # UserCreationForm fields, built-in validators
    for fragment in (os.environ.get("DJANGO_SECRET_KEY") or "", "django-insecure-scaffold-only-change-me"):
        if fragment:
            assert fragment not in body  # key material never leaks


def test_post_creates_superuser_and_audits(client):
    response = client.post(reverse("ui:setup_wizard"),
                           {"username": "WIZ-admin", "password1": PASSWORD, "password2": PASSWORD})
    assert response.status_code == 200 and "done" in response.content.decode().lower()
    admin = User.objects.get(username="WIZ-admin")
    assert admin.is_superuser and admin.is_staff
    assert AuditLog.objects.filter(action="create", entity="User", entity_id=str(admin.pk)).exists()


def test_second_post_refuses_already_set_up(client):
    User.objects.create_superuser("WIZ-first", password=PASSWORD)
    body = client.post(reverse("ui:setup_wizard"),
                       {"username": "WIZ-second", "password1": PASSWORD, "password2": PASSWORD}).content.decode()
    assert "already set up" in body.lower()
    assert not User.objects.filter(username="WIZ-second").exists()


def test_get_redirects_to_login_once_superuser_exists(client):
    User.objects.create_superuser("WIZ-first", password=PASSWORD)
    response = client.get(reverse("ui:setup_wizard"))
    assert response.status_code == 302 and reverse("login") in response["Location"]


@override_settings(SCHED_REQUIRE_LOGIN=True)  # P40 A0 unblock: gate must not brick first-run
def test_gate_on_fresh_db_still_serves_wizard(client):
    assert client.get(reverse("ui:setup_wizard")).status_code == 200


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_gate_on_with_superuser_still_redirects_to_login(client):
    User.objects.create_superuser("WIZ-first", password=PASSWORD)
    response = client.get(reverse("ui:setup_wizard"))
    assert response.status_code == 302 and reverse("login") in response["Location"]
