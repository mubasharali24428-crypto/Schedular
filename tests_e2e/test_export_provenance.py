"""Provenance for the surfaces a HUMAN reads, without touching machine bytes.

The audit asked for "MOCK" inside the downloaded CSV/ICS/PDF. That is already an
A0 decision, not an oversight: P62 (`tests_e2e/test_mock_disclaimers.py`) froze
export/*.py machine-clean, because a CSV comment line breaks parsers and the
P55 shapes are pinned. So the label goes where a person reads it — the printed
card and the digest email body — and these tests pin BOTH halves, so nobody
reintroduces the file-bytes version by accident and nobody loses the label.
"""
from __future__ import annotations

import pytest

from export.build import to_csv
from export.formats import build_ics
from export.weekly_email import send_weekly
from scheduler.models import Room, Session
from scheduler.models_windows import RoomWindow
from scheduler.views_ui import data_provenance, provenance_line

ROW = {"session_id": "S1", "day": 0, "start": "09:00", "end": "10:30", "room_id": "R101"}


def test_resolver_reads_the_stored_labels():
    assert data_provenance(["MOCK:freshers", "MOCK:seniors"]) == "MOCK"
    assert data_provenance(["MOCK:freshers", "OFFICIAL:lab-a"]) == "OFFICIAL"
    assert data_provenance([""]) == "MOCK"  # nothing declared is not official


def test_provenance_line_words_both_cases():
    assert "never an official timetable" in provenance_line("MOCK")
    assert "official in the app" in provenance_line("OFFICIAL")


def test_machine_bytes_stay_clean():
    """The P62 half: no human disclaimer may leak into a parsed artifact."""
    csv_text = to_csv([ROW], version="2026-FALL/CSE")
    assert csv_text.splitlines()[0].startswith("session,day")
    assert "PROVENANCE" not in csv_text
    ics = build_ics([ROW], version="2026-FALL/CSE")
    assert "X-WR-CALDESC" not in ics


@pytest.fixture
def mock_windows(db):
    room = Room.objects.create(code="R-PROV-1", capacity=60, type="theory", home_dept="CSE")
    RoomWindow.objects.create(room=room, days=[0, 2], start="11:00", end="14:00",
                              applies_to="MOCK:freshers", source="MOCK")
    Session.objects.create(code="S-PROV-1", course="CS-110 FCP", duration_min=90,
                           section_ids=["C1S1"], combined_strength=45, teacher="t-prov",
                           required_room_type="theory", dept="CSE")
    yield room
    room.delete()


def test_csv_route_downloads_parseable_rows(client, django_user_model, mock_windows):
    from django.urls import reverse
    user = django_user_model.objects.create_superuser("zz-prov", "p@x.invalid", "pw-1")
    client.force_login(user)
    try:
        body = client.get(reverse("ui:export_csv")).content.decode()
        assert body.splitlines()[0].startswith("session,day")  # first line is data, not prose
    finally:
        user.delete()


def test_printed_card_refuses_without_a_publication(client, django_user_model, mock_windows):
    """Cards print a PUBLISHED snapshot; with none they must say so, not print
    an unlabelled empty sheet (the reason the labelled-200 case needs a publish)."""
    from django.urls import reverse
    user = django_user_model.objects.create_superuser("zz-prov2", "p2@x.invalid", "pw-1")
    client.force_login(user)
    try:
        assert client.get(reverse("ui:print_card"), {"teacher": "t-prov"}).status_code == 400
    finally:
        user.delete()


def test_digest_email_body_is_labelled_and_attachments_are_untouched(monkeypatch):
    captured = {}

    class FakeMessage:
        def __init__(self, subject, body, sender, to):
            captured["subject"], captured["body"] = subject, body

        def attach(self, name, content, kind):
            captured.setdefault("files", {})[name] = content

        def send(self):
            captured["sent"] = True

    import export.weekly_email as we
    monkeypatch.setattr(we, "EmailMessage", FakeMessage)
    monkeypatch.setattr(we, "_smtp_configured", lambda: True)
    result = send_weekly([ROW], "2026-FALL/CSE", ["hod@example.test"],
                         provenance_line=provenance_line("MOCK"))
    assert result["sent"] is True
    assert "Provenance: MOCK" in captured["body"]
    # the attachments themselves carry no label (frozen machine shapes)
    assert all("Provenance" not in text for text in captured["files"].values())
