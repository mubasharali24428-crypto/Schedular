"""FaceScope-alignment security suite (A0 unblock, 2026-09-30).

Proves the parity claims in docs/facescope_alignment.md:
* health probes respond (FaceScope /api/health + /api/ready pattern)
* SCHED_REQUIRE_LOGIN gates reads (redirect) and writes (role gate)
* teacher role cannot mutate; admin role can, and the audit row records
  the real actor + an IP the caller could not choose for itself
  (FaceScope audit_service pattern, hardened by fix #40)
* GET never mutates (delete/publish routes reject it)
* login is throttled 10/min per IP (FaceScope auth tier, fail-open)
* password policy matches the FaceScope NIST-style rules
* default dev mode (DEBUG=True) stays open — regression guard for the suite

Needs Django installed (`pip install -r requirements.txt`).
"""
from __future__ import annotations

import pytest

from django.core.management import call_command

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import Client, override_settings
from django.urls import reverse

from django.contrib.auth.password_validation import validate_password

from scheduler.models import Room
from scheduler.models_audit import AuditLog


pytestmark = pytest.mark.django_db


@pytest.fixture()
def client():
    """seed_mock writes DATA; the `db` fixture rolls it back, so the users these
    tests create need no teardown."""
    call_command("seed_mock", verbosity=0)
    return Client()


@pytest.fixture
def admin_user():
    User.objects.filter(username="sec-admin").delete()
    return User.objects.create_superuser("sec-admin", password="Align-Admin-2026!")


@pytest.fixture
def teacher_user():
    User.objects.filter(username="sec-teacher").delete()
    return User.objects.create_user("sec-teacher", password="Align-Teacher-2026!")


# --- Health probes ----------------------------------------------------------
def test_healthz_reports_liveness(client):
    response = client.get("/healthz/")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok" and body["service"] == "scheduler"


def test_readyz_reports_database_readiness(client):
    response = client.get("/readyz/")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok" and body["database"] == "ok"  # P69 shape (was ready/True)


# --- Default mode (regression guard for the existing suite) -----------------
def test_login_page_renders_facestyle_card(client):
    response = client.get(reverse("login"))
    assert response.status_code == 200
    body = response.content.decode()
    for marker in ("Faculty Scheduler", "Sign In", "Username", "Password"):
        assert marker in body, f"login page missing {marker!r}"


def test_dev_mode_stays_open_so_pilot_loop_is_unchanged(client):
    assert settings.SCHED_REQUIRE_LOGIN is False, "DEBUG=True default must not gate"
    assert client.get(reverse("ui:dashboard")).status_code == 200


# --- Enforced mode ----------------------------------------------------------
@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_enforced_mode_redirects_anonymous_reads_to_login(client):
    response = client.get(reverse("ui:dashboard"))
    assert response.status_code == 302
    assert reverse("login") in response["Location"]
    assert "next=" in response["Location"]


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_hx_anonymous_write_gets_redirect_instead_of_silent_failure(client):
    response = client.post(reverse("ui:rooms"), {}, HTTP_HX_REQUEST="true")
    assert response.status_code == 401
    assert response["HX-Redirect"].startswith(reverse("login"))


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_teacher_role_cannot_mutate_timetable_data(client, teacher_user):
    client.force_login(teacher_user)
    response = client.post(reverse("ui:rooms"), {"name": "SEC-TEACHER-ROOM", "capacity": 40})
    assert response.status_code == 403
    assert not Room.objects.filter(code="SEC-TEACHER-ROOM").exists()
    client.logout()


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_admin_role_can_mutate_and_the_audit_row_records_actor_and_ip(client, admin_user):
    """Fix #40 over HTTP, and the CLOSED case: `SCHED_TRUSTED_PROXIES` is empty, so
    nothing is trusted and the audited IP is the socket peer - the one address the
    caller cannot forge. This assertion used to be the vulnerability: it required
    a spoofed `X-Forwarded-For` to become the audited IP, which meant any caller
    could choose the IP recorded against their own action."""
    Room.objects.filter(code="SEC-AUDIT-ROOM").delete()
    client.force_login(admin_user)
    response = client.post(
        reverse("ui:rooms"),
        {"name": "SEC-AUDIT-ROOM", "capacity": 45, "type": "theory"},
        HTTP_X_FORWARDED_FOR="203.0.113.9",
    )
    assert response.status_code == 200
    assert Room.objects.filter(code="SEC-AUDIT-ROOM").exists()

    entry = AuditLog.objects.filter(entity="Room", note="SEC-AUDIT-ROOM").latest("id")
    assert entry.actor == "sec-admin", "audit must record the real actor, not 'admin-ui'"
    assert entry.ip_address == "127.0.0.1", "the socket peer, which the caller cannot choose"
    assert entry.ip_address != "203.0.113.9", "a spoofed X-Forwarded-For is not the caller IP"
    client.logout()


@override_settings(SCHED_REQUIRE_LOGIN=True, SCHED_TRUSTED_PROXIES="127.0.0.1")
def test_a_forwarded_ip_from_behind_a_declared_proxy_is_honoured(client, admin_user):
    """The other half of fix #40, so "trust nothing by default" does not quietly
    become "never able to record the real client". With the immediate peer listed
    in `SCHED_TRUSTED_PROXIES`, the header is the proxy's report of its client and
    is believed - and it is walked RIGHT to LEFT, so the caller prepending
    `9.9.9.9` to the chain still gets `203.0.113.9` recorded."""
    Room.objects.filter(code="SEC-PROXY-ROOM").delete()
    client.force_login(admin_user)
    response = client.post(
        reverse("ui:rooms"),
        {"name": "SEC-PROXY-ROOM", "capacity": 46, "type": "theory"},
        HTTP_X_FORWARDED_FOR="9.9.9.9, 203.0.113.9",
    )
    assert response.status_code == 200

    entry = AuditLog.objects.filter(entity="Room", note="SEC-PROXY-ROOM").latest("id")
    assert entry.actor == "sec-admin"
    assert entry.ip_address == "203.0.113.9", "the address the trusted proxy saw"
    client.logout()


# --- Method safety: GET never mutates ---------------------------------------
def test_get_cannot_delete_a_session(client):
    assert client.get(reverse("ui:sessions")).status_code == 200
    assert client.get(reverse("ui:session_delete", args=[1])).status_code == 405


def test_get_cannot_publish_or_archive(client):
    assert client.get(reverse("ui:publish", args=[1])).status_code == 405
    assert client.get(reverse("ui:archive", args=[1])).status_code == 405


# --- Login throttle (FaceScope auth tier: 10/min/IP, fail-open) -------------
def test_login_throttle_returns_429_after_the_auth_tier_limit(client):
    cache.clear()
    try:
        url = reverse("login")
        first = client.post(url, {"username": "nobody", "password": "wrong"})
        assert first.status_code != 429, "first attempts must pass the limiter"
        for _ in range(9):
            client.post(url, {"username": "nobody", "password": "wrong"})
        limited = client.post(url, {"username": "nobody", "password": "wrong"})
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers
    finally:
        cache.clear()


def test_logout_is_post_only_django5_contract(client):
    assert client.get(reverse("logout")).status_code == 405
    assert client.post(reverse("logout")).status_code == 302


# --- Password policy (FaceScope services/password_policy.py parity) ---------
def test_password_policy_rejects_trivially_guessable_secrets():
    for weak in ("short", "password", "1234567890123", "abcdabcdabcd", "qwertyuiop"):
        with pytest.raises(ValidationError):
            validate_password(weak)


def test_password_policy_accepts_a_real_passphrase():
    validate_password("correct-horse-battery-staple-42")
