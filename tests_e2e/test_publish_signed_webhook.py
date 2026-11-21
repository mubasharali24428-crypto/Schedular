"""1.1 — the publish webhook, proven end to end at the wire.

The outbox wiring is pinned in-app (test_phase1_publish: dispatch after commit,
delivery rows recorded, retry identity) and the signing primitive in
test_webhooks. What neither proves is the contract a RECEIVER depends on: that
a real publish POST — view → services.publish_version → outbox dispatch →
webhooks.post_event — puts an `X-Sched-Signature` header on the wire that
verifies as HMAC-SHA256 over the exact received bytes with the endpoint's own
secret. This test captures the outbound urllib Request at the transport
boundary (the only stub: no socket) and verifies it the way a receiver would.

Pinned in tests_e2e/test_publish_signed_webhook.py.
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client, override_settings
from django.urls import reverse

from scheduler import webhooks
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_publish import PublishEvent, WebhookDelivery
from scheduler.models_version import TimetableVersion

PREFIX = "W1-"
WEBHOOK_URL = "https://erp.example.test/hook"
SECRET = "receiver-secret"


class _CapturingOpener:
    """Transport stand-in: records the signed Request, answers 200.

    post_event's signature is computed BEFORE this boundary (inside the
    urllib.request.Request it builds), so what is captured is byte-for-byte
    what a real receiver would read — only the socket is stubbed out.
    """

    def __init__(self):
        self.requests: list = []

    def open(self, req, timeout=None):  # noqa: ARG002 — opener signature
        self.requests.append(req)

        class _Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return _Resp()


@pytest.fixture
def capture(monkeypatch):
    cap = _CapturingOpener()
    monkeypatch.setattr(webhooks, "_OPENER", cap)
    return cap


def _admin(username="w1-admin"):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    user.is_staff = True
    user.save()
    return user


def _seed_world():
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": PREFIX + " course", "duration_min": 60, "combined_strength": 30,
        "section_ids": ["SEC1"]})
    Room.objects.get_or_create(code=PREFIX + "R1", defaults={
        "capacity": 60, "type": "theory", "home_dept": PREFIX + "DEPT"})
    version = TimetableVersion.objects.create(
        semester=PREFIX + "SEM", department=PREFIX + "DEPT", state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1",
                              day=0, start="09:00", end="10:00", room_id=PREFIX + "R1")
    return version


@pytest.mark.django_db(transaction=True)
@override_settings(SCHED_WEBHOOK_URL=WEBHOOK_URL, SCHED_WEBHOOK_SECRET=SECRET)
def test_a_real_publish_puts_a_verifiable_signed_post_on_the_wire(capture):
    client = Client()
    client.force_login(_admin())
    version = _seed_world()

    response = client.post(reverse("ui:publish", args=[version.pk]), {})
    assert response.status_code == 204, response.content

    # the outbox recorded the event, and the delivery attempt succeeded
    event = PublishEvent.objects.get(version__pk=version.pk)
    delivery = WebhookDelivery.objects.get(event=event)
    assert delivery.ok is True and delivery.status_code == 200
    assert delivery.url == WEBHOOK_URL

    # exactly one POST went out (the settings endpoint is the only subscriber)
    assert len(capture.requests) == 1
    req = capture.requests[0]
    headers = {name.lower(): value for name, value in req.header_items()}
    body = req.data
    assert req.get_method() == "POST"
    assert req.get_full_url() == WEBHOOK_URL
    assert headers["x-sched-event"] == webhooks.EVENT

    # receiver-side verification: HMAC-SHA256 over the EXACT received bytes
    assert headers["x-sched-signature"] == webhooks.sign(body, SECRET)

    payload = json.loads(body)
    assert payload["event"] == webhooks.EVENT
    assert payload["label"] == f"{PREFIX}SEM/{PREFIX}DEPT"
    assert payload["placed"] == 1 and payload["conflicts"] == 0
    assert payload["event_id"] == str(event.event_id)
    assert payload["delivery_id"] == str(delivery.delivery_id)
    assert payload["revision"], "the receiver can pin the snapshot revision"


@pytest.mark.django_db(transaction=True)
@override_settings(SCHED_WEBHOOK_URL=WEBHOOK_URL, SCHED_WEBHOOK_SECRET=SECRET)
def test_a_tampered_body_fails_receiver_verification(capture):
    """The negative half of the same contract: flip one byte of the payload and
    the signature no longer verifies — proving the test above pinned a real
    HMAC and not a string comparison that always passes."""
    client = Client()
    client.force_login(_admin())
    version = _seed_world()
    client.post(reverse("ui:publish", args=[version.pk]), {})
    body = bytearray(capture.requests[0].data)
    body[body.index(b"{") + 1] = ord(" ")
    assert webhooks.sign(bytes(body), SECRET) != capture.requests[0].headers["X-sched-signature"]
