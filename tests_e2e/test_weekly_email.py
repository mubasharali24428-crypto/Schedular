"""A5 P54 — weekly export email: one message, CSV+ICS attached (locmem backend)."""
from __future__ import annotations

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core import mail  # noqa: E402
from django.test import override_settings  # noqa: E402

from export.weekly_email import send_weekly  # noqa: E402

LOCMEM = "django.core.mail.backends.locmem.EmailBackend"
HOST = {"EMAIL_BACKEND": LOCMEM, "EMAIL_HOST": "smtp.weekly.test"}
LABEL = "2026S1/CSE"
ROWS = [
    {"session_id": "S1", "day": 0, "start": "11:00", "end": "12:00", "room_id": "R101"},
    {"session_id": "S2", "day": 1, "start": "14:30", "end": "15:30", "room_id": "L201"},
]


def _outbox():
    mail.outbox = getattr(mail, "outbox", [])
    mail.outbox.clear()
    return mail.outbox


@override_settings(**HOST)
def test_published_rows_send_one_message_with_csv_and_ics():
    outbox = _outbox()
    assert send_weekly(ROWS, LABEL, ["hod@example.test"]) == {
        "sent": True, "label": LABEL, "rows": 2, "to": ["hod@example.test"]}
    assert len(outbox) == 1
    message = outbox[0]
    assert LABEL in message.subject
    assert message.to == ["hod@example.test"]
    assert len(message.attachments) == 2
    bodies = {name: body for name, body, _mime in message.attachments}
    assert f"timetable-{LABEL}.csv" in bodies and f"timetable-{LABEL}.ics" in bodies
    assert "S1" in bodies[f"timetable-{LABEL}.csv"]
    assert "BEGIN:VCALENDAR" in bodies[f"timetable-{LABEL}.ics"]


@override_settings(**HOST)
def test_no_recipients_never_sends():
    outbox = _outbox()
    assert send_weekly(ROWS, LABEL, [])["sent"] is False
    assert send_weekly(ROWS, LABEL, None)["sent"] is False
    assert outbox == []


@override_settings(EMAIL_BACKEND=LOCMEM)  # EMAIL_HOST defaults to localhost = disabled
def test_no_smtp_env_never_sends():
    outbox = _outbox()
    assert send_weekly(ROWS, LABEL, ["hod@example.test"])["sent"] is False
    assert outbox == []


@override_settings(**HOST)
def test_nothing_published_is_graceful_never_raises():
    outbox = _outbox()
    assert send_weekly([], LABEL, ["hod@example.test"])["sent"] is False
    assert send_weekly(None, LABEL, ["hod@example.test"])["sent"] is False
    assert outbox == []


@override_settings(EMAIL_BACKEND="no.such.Backend", EMAIL_HOST="smtp.weekly.test")
def test_send_failure_is_fail_safe_false_not_loud():
    outbox = _outbox()
    assert send_weekly(ROWS, LABEL, ["hod@example.test"])["sent"] is False
    assert outbox == []
