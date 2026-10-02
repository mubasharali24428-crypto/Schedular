"""P53 — webhook tests (monkeypatched urlopen; no network, no sleeping)."""
import json
import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.test import override_settings  # noqa: E402
from scheduler import webhooks  # noqa: E402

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
