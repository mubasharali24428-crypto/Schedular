"""Password reset: token flow, no enumeration, no-SMTP refusal and throttling."""
from __future__ import annotations

import re

import pytest
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import Client
from django.urls import reverse

from scheduler.auth_views import RESET_ATTEMPTS

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _mail_and_cache(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.DEFAULT_FROM_EMAIL = "scheduler@example.edu"
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def user():
    return User.objects.create_user(
        "reset-user", email="reset@example.edu", password="old-password-123")


def _link_from(message) -> str:
    match = re.search(r"https?://[^\s]+/accounts/reset/[^\s]+", message.body)
    assert match, message.body
    return match.group(0)


def test_login_page_offers_reset():
    body = Client().get("/accounts/login/").content.decode()
    assert reverse("password_reset") in body
    assert "Forgot your password?" in body


def test_reset_form_and_done_page_render():
    client = Client()
    assert client.get("/accounts/password-reset/").status_code == 200
    assert client.get("/accounts/password-reset/done/").status_code == 200


def test_known_email_gets_a_single_use_link_and_sets_a_new_password(user):
    client = Client()
    response = client.post("/accounts/password-reset/", {"email": user.email})
    assert response.status_code == 302
    assert response.url == reverse("password_reset_done")
    assert len(mail.outbox) == 1
    assert "Reset your Faculty Scheduler password" in mail.outbox[0].subject
    assert user.username in mail.outbox[0].body

    link = _link_from(mail.outbox[0])
    token_url = client.get(link)
    assert token_url.status_code == 302, "the token is moved out of the URL"
    form_url = token_url.url
    assert client.get(form_url).status_code == 200

    done = client.post(form_url, {
        "new_password1": "Brand-new-pass-456",
        "new_password2": "Brand-new-pass-456",
    })
    assert done.status_code == 302
    assert done.url == reverse("password_reset_complete")
    assert authenticate(username=user.username, password="Brand-new-pass-456") is not None


def test_unknown_email_gets_the_same_answer_and_no_mail(user):
    client = Client()
    response = client.post("/accounts/password-reset/", {"email": "nobody@example.edu"})
    assert response.status_code == 302
    assert response.url == reverse("password_reset_done")
    assert mail.outbox == []


def test_inactive_account_gets_no_mail(user):
    user.is_active = False
    user.save(update_fields=["is_active"])
    client = Client()
    assert client.post("/accounts/password-reset/", {"email": user.email}).status_code == 302
    assert mail.outbox == []


def test_unconfigured_smtp_is_a_form_error_not_a_500(settings, user):
    settings.EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    settings.EMAIL_HOST = "localhost"
    client = Client()
    response = client.post("/accounts/password-reset/", {"email": user.email})
    assert response.status_code == 200
    assert "Email delivery is not configured" in response.content.decode()
    assert mail.outbox == []


def test_reset_requests_are_throttled_per_address(user):
    client = Client()
    for _ in range(RESET_ATTEMPTS):
        assert client.post("/accounts/password-reset/", {"email": user.email}).status_code == 302
    blocked = client.post("/accounts/password-reset/", {"email": user.email})
    assert blocked.status_code == 200
    assert "Too many password reset requests" in blocked.content.decode()


def test_mismatched_passwords_are_rejected(user):
    client = Client()
    client.post("/accounts/password-reset/", {"email": user.email})
    form_url = client.get(_link_from(mail.outbox[0])).url
    response = client.post(form_url, {
        "new_password1": "Brand-new-pass-456",
        "new_password2": "Different-pass-789",
    })
    assert response.status_code == 200
    user.refresh_from_db()
    assert user.check_password("old-password-123")
