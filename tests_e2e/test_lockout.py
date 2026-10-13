# A5 P48 spec ONLY — A0 implements the per-account lockout in
# scheduler/security.py after you. Do NOT implement here; these tests stay RED until then.
"""Lockout-after-N failed logins (P48 — closes Phase 4 / FaceScope backlog item).

Contract A0 must implement in scheduler/security.py (READ-ONLY for A5):
* Settings: SCHED_LOCKOUT_ATTEMPTS (default 5), SCHED_LOCKOUT_SECONDS (default 900).
* N consecutive failed logins for one username -> next attempt blocked with 429
  + Retry-After header (same idiom as the per-IP throttle in test_security_alignment).
* Keyed per-ACCOUNT (username), not per-IP; a successful login resets the counter.
* Lockout failures are NOT audited (AuditLog is scheduler/ — out of lane, untested).
"""
from __future__ import annotations

import time

import pytest

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, override_settings
from django.urls import reverse

USERS = ("lo-a", "lo-b-alice", "lo-b-bob", "lo-c-cal", "lo-c-u", "lo-d")
PASSWORD = "Lockout-Pass-1!"

pytestmark = pytest.mark.django_db


@pytest.fixture()
def client():
    """seed_mock writes DATA. `db` rolls the transaction back per test, so the
    users this creates disappear on their own -- no teardown."""
    call_command("seed_mock", verbosity=0)
    for name in USERS:
        User.objects.filter(username=name).delete()
        User.objects.create_user(name, password=PASSWORD)
    return Client()


def _post(client, username, password, ip):
    return client.post(
        reverse("login"),
        {"username": username, "password": password},
        HTTP_X_FORWARDED_FOR=ip,
    )


def _failures(client, username, n, ip):
    for _ in range(n):
        _post(client, username, "wrong-password", ip)


@override_settings(SCHED_LOCKOUT_ATTEMPTS=5, SCHED_LOCKOUT_SECONDS=900)
def test_five_consecutive_failures_block_the_sixth_attempt(client):
    cache.clear()
    try:
        ip = "10.20.48.1"
        _failures(client, "lo-a", 5, ip)
        blocked = _post(client, "lo-a", "wrong-password", ip)
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers
    finally:
        cache.clear()


@override_settings(SCHED_LOCKOUT_ATTEMPTS=5, SCHED_LOCKOUT_SECONDS=900)
def test_lockout_is_per_account_not_per_ip(client):
    cache.clear()
    try:
        ip = "10.20.48.2"
        _failures(client, "lo-b-alice", 5, ip)
        assert _post(client, "lo-b-alice", "wrong-password", ip).status_code == 429
        other = _post(client, "lo-b-bob", "wrong-password", ip)
        assert other.status_code not in (429, 403)
    finally:
        cache.clear()


# SCHED_TRUSTED_PROXIES="127.0.0.1" is what lets this test vary its throttle key.
# Since fix #40 `client_ip()` trusts nothing by default, so the peer (`127.0.0.1`)
# is the key for every POST and the per-IP AUTH_TIER limit of 10/min fires on the
# 11th - long before the lockout behaviour under test. Declaring the test client
# as the trusted proxy restores the per-IP varying the case is written around
# (max 10 POSTs on any one key, at the limit and still allowed). The default
# stays closed; only this one case opts in.
@override_settings(SCHED_LOCKOUT_ATTEMPTS=5, SCHED_LOCKOUT_SECONDS=900,
                   SCHED_TRUSTED_PROXIES="127.0.0.1")
def test_successful_login_resets_the_counter(client):
    cache.clear()
    try:
        _failures(client, "lo-c-cal", 5, "10.20.48.3")
        assert _post(client, "lo-c-cal", "wrong-password", "10.20.48.3").status_code == 429
        ip = "10.20.48.4"
        _failures(client, "lo-c-u", 4, ip)
        assert _post(client, "lo-c-u", PASSWORD, ip).status_code not in (429, 403)
        client.logout()
        _failures(client, "lo-c-u", 4, ip)
        assert _post(client, "lo-c-u", "wrong-password", ip).status_code not in (429, 403)
    finally:
        cache.clear()


@override_settings(SCHED_LOCKOUT_ATTEMPTS=5, SCHED_LOCKOUT_SECONDS=1)
def test_lockout_expires_after_the_timeout(client):
    cache.clear()
    try:
        ip = "10.20.48.5"
        _failures(client, "lo-d", 5, ip)
        assert _post(client, "lo-d", "wrong-password", ip).status_code == 429
        time.sleep(1.2)
        assert _post(client, "lo-d", "wrong-password", ip).status_code not in (429, 403)
    finally:
        cache.clear()
