"""P40 (A3) — first-run setup wizard: posture, admin creation, guards.

fix #39 added the one-time token. `test_post_creates_superuser_and_audits` used to
pin the VULNERABILITY — that a POST with no credential of any kind minted a
superuser — so it now mints one through `manage.py createsuperuser_token`'s
service and its negative twin sits next to it. What the wizard may show and when it
redirects is unchanged.
"""
import os

import pytest

from django.contrib.auth.models import User
from django.test import Client, override_settings
from django.urls import reverse

from scheduler import services
from scheduler.models_audit import AuditLog

PASSWORD = "C0rrect!Vault42"

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def no_live_token():
    """Setup tokens live in the project cache (file-backed), not the test DB.

    Cleared on both sides so a token minted here cannot linger into the next test
    or into the developer's own /setup/ page.
    """
    services.revoke_setup_token()
    yield
    services.revoke_setup_token()


@pytest.fixture
def client():
    assert not User.objects.filter(is_superuser=True).exists()  # wizard only runs pre-setup
    return Client()


def test_get_renders_steps_and_posture_without_secret_value(client):
    body = client.get(reverse("ui:setup_wizard")).content.decode()
    assert "Step 1" in body and "Step 2" in body and "Step 3" in body
    assert "DEBUG" in body and "Secret key" in body and "Allowed hosts" in body
    assert 'name="password1"' in body  # UserCreationForm fields, built-in validators
    assert 'name="setup_token"' in body  # fix #39: the form itself asks for the token
    for fragment in (os.environ.get("DJANGO_SECRET_KEY") or "", "django-insecure-"):
        if fragment:
            assert fragment not in body  # key material (or its scaffold marker) never leaks


def test_post_creates_superuser_and_audits(client):
    response = client.post(reverse("ui:setup_wizard"),
                           {"username": "WIZ-admin", "password1": PASSWORD,
                            "password2": PASSWORD, "setup_token": services.issue_setup_token()})
    assert response.status_code == 200 and "done" in response.content.decode().lower()
    admin = User.objects.get(username="WIZ-admin")
    assert admin.is_superuser and admin.is_staff
    assert AuditLog.objects.filter(action="create", entity="User", entity_id=str(admin.pk)).exists()


def test_anonymous_post_without_a_token_creates_nothing(client):
    """fix #39: this is the race. It used to mint a superuser for whoever reached
    /setup/ first, with no credential at all."""
    response = client.post(reverse("ui:setup_wizard"),
                           {"username": "WIZ-anon", "password1": PASSWORD, "password2": PASSWORD})
    assert response.status_code == 200, "a form error, not a 500 and not a redirect"
    assert not User.objects.filter(username="WIZ-anon").exists()
    assert not AuditLog.objects.filter(entity="User").exists(), "no row, no audit entry"
    assert "setup token" in response.content.decode().lower()  # the operator is told why


def test_a_near_miss_token_is_refused_and_the_real_one_still_works(client):
    """A guess must not consume the operator's token either."""
    token = services.issue_setup_token()
    wrong = token[:-1] + ("x" if token[-1] != "x" else "y")
    body = client.post(reverse("ui:setup_wizard"),
                       {"username": "WIZ-guess", "password1": PASSWORD,
                        "password2": PASSWORD, "setup_token": wrong}).content.decode()
    assert not User.objects.filter(username="WIZ-guess").exists()
    assert "setup token" in body.lower()
    accepted = client.post(reverse("ui:setup_wizard"),
                           {"username": "WIZ-real", "password1": PASSWORD,
                            "password2": PASSWORD, "setup_token": token})
    assert accepted.status_code == 200 and User.objects.filter(username="WIZ-real").exists()


def test_second_post_refuses_already_set_up(client):
    User.objects.create_superuser("WIZ-first", password=PASSWORD)
    body = client.post(reverse("ui:setup_wizard"),
                       {"username": "WIZ-second", "password1": PASSWORD,
                        "password2": PASSWORD, "setup_token": "irrelevant"}).content.decode()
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
