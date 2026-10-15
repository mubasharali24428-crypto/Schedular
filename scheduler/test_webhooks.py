"""P53 — webhook tests (monkeypatched urlopen; no network, no sleeping)."""
import json

import pytest

from django.test import override_settings
from scheduler import webhooks

URL = "https://erp.example.test/hook"
SECRET = "s3cret"


class _Resp:
    def __init__(self, status=200):
        self.status = status
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


def _hdrs(req):
    out = dict(getattr(req, "headers", {}))
    out.update(getattr(req, "unredirected_hdrs", {}))
    return {str(k).lower(): v for k, v in out.items()}


@override_settings(SCHED_WEBHOOK_URL=URL, SCHED_WEBHOOK_SECRET=SECRET)
def test_sends_signed_post(monkeypatch):
    seen = {}
    def fake(req, timeout=None):
        seen.update(req=req, timeout=timeout)
        return _Resp(200)
    monkeypatch.setattr(webhooks.urllib.request, "urlopen", fake)
    assert webhooks.fire_publish("2026S1/CSE", 20, 20, 0) is True
    req, h, body = seen["req"], _hdrs(seen["req"]), seen["req"].data
    assert req.full_url == URL and seen["timeout"] == 5
    assert h["content-type"] == "application/json"
    assert h["x-sched-event"] == "timetable.published"
    assert h["x-sched-signature"] == webhooks.sign(body, SECRET)
    p = json.loads(body)
    assert p["event"] == "timetable.published" and p["label"] == "2026S1/CSE"
    assert (p["placed"], p["total"], p["conflicts"]) == (20, 20, 0) and p["at"]


@override_settings(SCHED_WEBHOOK_URL="", SCHED_WEBHOOK_SECRET=SECRET)
def test_disabled_no_send(monkeypatch):
    monkeypatch.setattr(webhooks.urllib.request, "urlopen", lambda *a, **k: 1 / 0)
    assert webhooks.fire_publish("L", 1, 1, 0) is False


@override_settings(SCHED_WEBHOOK_URL=URL, SCHED_WEBHOOK_SECRET="")
def test_secret_blank_raises(monkeypatch):
    monkeypatch.setattr(webhooks.urllib.request, "urlopen", lambda *a, **k: 1 / 0)
    with pytest.raises(ValueError):
        webhooks.fire_publish("L", 1, 1, 0)


@override_settings(SCHED_WEBHOOK_URL=URL, SCHED_WEBHOOK_SECRET=SECRET)
def test_network_error_false(monkeypatch):
    def boom(*a, **k):
        raise OSError("down")
    monkeypatch.setattr(webhooks.urllib.request, "urlopen", boom)
    assert webhooks.fire_publish("L", 1, 1, 0) is False


@override_settings(SCHED_WEBHOOK_URL=URL, SCHED_WEBHOOK_SECRET=SECRET)
def test_non_2xx_false(monkeypatch):
    monkeypatch.setattr(webhooks.urllib.request, "urlopen", lambda *a, **k: _Resp(500))
    assert webhooks.fire_publish("L", 1, 1, 0) is False


# --- wiring: publish view fires the webhook, and a failure never breaks publish ---

@pytest.mark.django_db
@override_settings(SCHED_WEBHOOK_URL=URL, SCHED_WEBHOOK_SECRET=SECRET)
def test_publish_view_fires_webhook_and_survives_failure(monkeypatch, admin_client):
    from scheduler.models_version import TimetableVersion
    sent = []
    monkeypatch.setattr(webhooks, "fire_publish", lambda *a: sent.append(a) or True)
    v = TimetableVersion.objects.create(semester="W1", department="WH", state="draft")
    r = admin_client.post(f"/publish/{v.pk}/")
    assert r.status_code in (200, 204, 302), r.status_code
    assert sent and sent[0][0] == "W1/WH"

    def boom(*a):
        raise ValueError("SCHED_WEBHOOK_SECRET blank")
    monkeypatch.setattr(webhooks, "fire_publish", boom)
    v2 = TimetableVersion.objects.create(semester="W2", department="WH", state="draft")
    assert admin_client.post(f"/publish/{v2.pk}/").status_code in (200, 204, 302)
    v2.refresh_from_db()
    assert v2.state == "published"
