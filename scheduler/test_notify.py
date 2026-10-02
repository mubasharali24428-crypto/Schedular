"""P45 — one locmem message per notifier; bogus backend raises (fail-loud)."""

import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core import mail  # noqa: E402
from django.test import override_settings  # noqa: E402

from scheduler import notify  # noqa: E402

LOCMEM = "django.core.mail.backends.locmem.EmailBackend"

def _outbox():
    if not hasattr(mail, "outbox"):
        mail.outbox = []
    mail.outbox.clear()
    return mail.outbox


@override_settings(EMAIL_BACKEND=LOCMEM)
def test_notify_publish():
    outbox = _outbox()
    notify.notify_publish("2026S1/CSE", "hod@example.test")
    assert len(outbox) == 1
    assert "published" in outbox[0].subject.lower()
    assert outbox[0].to == ["hod@example.test"]


@override_settings(EMAIL_BACKEND=LOCMEM)
def test_notify_request_waiting():
    outbox = _outbox()
    notify.notify_request_waiting(7, "Alice", "hod@example.test")
    assert len(outbox) == 1
    assert "waiting" in outbox[0].subject.lower()
    assert outbox[0].to == ["hod@example.test"]


@override_settings(EMAIL_BACKEND=LOCMEM)
def test_notify_repair_applied():
    outbox = _outbox()
    notify.notify_repair_applied("2026S1/CSE", 2, 20, "admin@example.test")
    assert len(outbox) == 1
    assert "repair" in outbox[0].subject.lower()
    assert outbox[0].to == ["admin@example.test"]


@override_settings(EMAIL_BACKEND="no.such.Backend")
def test_bogus_backend_raises():
    with pytest.raises(ImportError):
        notify.notify_publish("2026S1/CSE", "hod@example.test")
