"""C2 — PWA + self-hosted web push.

The manifest and service worker are real static files; subscriptions are
stored per browser with the endpoint unique; delivery is OPTIONAL (pywebpush
+ SCHED_VAPID_*) and skips honestly when absent — the inbox/email channels
stand, and no channel failure can fail a publish.
"""
from __future__ import annotations

import json
import sys

import pytest
from django.test import Client
from django.urls import reverse

from scheduler import services
from scheduler.models_notify import PushSubscription

pytestmark = pytest.mark.django_db

PREFIX = "C2-"
SUB = {"endpoint": "https://push.example.com/send/abc",
       "keys": {"p256dh": "BKeyC2P256DHKeyString", "auth": "AuthKeyC2"}}


def _login(username=PREFIX + "user"):
    from django.contrib.auth.models import User
    user = User.objects.create_user(username, password="x")
    client = Client()
    client.force_login(user)
    return user, client


def test_manifest_and_service_worker_exist():
    from pathlib import Path
    base = Path(__file__).resolve().parents[1]
    assert (base / "static/pwa/manifest.webmanifest").is_file()
    assert (base / "static/pwa/sw.js").is_file()
    assert (base / "static/pwa/icon.svg").is_file()
    sw = (base / "static/pwa/sw.js").read_text()
    assert "showNotification" in sw and "notificationclick" in sw


def test_subscribe_stores_and_renews():
    user, client = _login()
    response = client.post(reverse("ui:push_subscribe"), data=json.dumps(SUB),
                           content_type="application/json")
    assert response.json()["ok"] is True and response.json()["created"] is True
    assert PushSubscription.objects.filter(user=user, endpoint=SUB["endpoint"]).exists()
    # Same browser re-subscribes (new keys): renew, not stack.
    renewed = dict(SUB, keys={"p256dh": "BRenewedKey", "auth": "AuthKeyC2"})
    response = client.post(reverse("ui:push_subscribe"), data=json.dumps(renewed),
                           content_type="application/json")
    assert response.json()["created"] is False
    assert PushSubscription.objects.filter(user=user).count() == 1


def test_subscribe_requires_login_and_https():
    client = Client()
    assert client.post(reverse("ui:push_subscribe"), data=json.dumps(SUB),
                       content_type="application/json").status_code == 403
    user, client = _login(PREFIX + "u2")
    insecure = dict(SUB, endpoint="http://push.example.com/send/abc")
    assert client.post(reverse("ui:push_subscribe"), data=json.dumps(insecure),
                       content_type="application/json").status_code == 400


def test_unsubscribe_is_owner_scoped():
    owner, client = _login()
    client.post(reverse("ui:push_subscribe"), data=json.dumps(SUB),
                content_type="application/json")
    stranger, other = _login(PREFIX + "stranger")
    response = other.post(reverse("ui:push_unsubscribe"),
                          data=json.dumps({"endpoint": SUB["endpoint"]}),
                          content_type="application/json")
    assert response.json()["deleted"] is False  # someone else's device
    response = client.post(reverse("ui:push_unsubscribe"),
                           data=json.dumps({"endpoint": SUB["endpoint"]}),
                           content_type="application/json")
    assert response.json()["deleted"] is True
    assert PushSubscription.objects.count() == 0


def test_send_push_skips_honestly_without_configuration():
    user, _ = _login()
    outcome = services.send_push(user, title="t")
    assert outcome == "skipped:vapid-unset"


def test_push_channel_delivers_when_configured(settings, monkeypatch):
    settings.SCHED_VAPID_PRIVATE_KEY = "private-key-c2"
    settings.SCHED_VAPID_PUBLIC_KEY = "public-key-c2"
    fake_calls = []

    fake = type(sys)("pywebpush")  # module-shaped stand-in
    fake.webpush = lambda **kwargs: fake_calls.append(kwargs)

    def _fake_fn():
        return fake.webpush
    monkeypatch.setattr(services, "_webpush_fn", _fake_fn)

    user, client = _login()
    client.post(reverse("ui:push_subscribe"), data=json.dumps(SUB),
                content_type="application/json")
    outcome = services.deliver_notification(
        user, "repair", title="Auto-repair draft", body="review it", url="/publish/")
    assert "push" in outcome
    assert len(fake_calls) == 1
    assert fake_calls[0]["subscription_info"]["endpoint"] == SUB["endpoint"]
    assert json.loads(fake_calls[0]["data"])["title"] == "Auto-repair draft"


def test_dead_subscription_is_pruned_not_fatal(settings, monkeypatch):
    settings.SCHED_VAPID_PRIVATE_KEY = "private-key-c2"
    settings.SCHED_VAPID_PUBLIC_KEY = "public-key-c2"

    class Dead:
        def __call__(self, **kwargs):
            raise Exception("410 Gone")
    fake = type(sys)("pywebpush")
    fake.webpush = Dead()
    monkeypatch.setattr(services, "_webpush_fn", lambda: fake.webpush)

    user, client = _login()
    client.post(reverse("ui:push_subscribe"), data=json.dumps(SUB),
                content_type="application/json")
    outcome = services.send_push(user, title="t")
    assert outcome == "skipped:no-subscriptions"
    assert PushSubscription.objects.count() == 0  # the dead endpoint pruned


def test_settings_card_states_the_posture_honestly():
    _, client = _login()
    response = client.get(reverse("ui:settings"))
    body = response.content.decode()
    assert 'id="push"' in body and "web push" in body.lower()
    assert "SCHED_VAPID_*" in body  # the unconfigured posture names its env
