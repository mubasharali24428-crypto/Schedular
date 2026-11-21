"""Rehearsal command: real solve + publish + ERP API + exports, on a tiny week."""
from __future__ import annotations

import io
import json

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from scheduler.models import Room, Session
from scheduler.models_notify import WebhookEndpoint
from scheduler.models_section import Section
from scheduler.models_token import ApiToken
from scheduler.models_version import TimetableVersion
from scheduler.models_windows import RoomWindow

pytestmark = pytest.mark.django_db

SEM, DEPT = "rehearsal-test", "REH"


@pytest.fixture
def tiny_week():
    Room.objects.create(code="RT1", name="Theory room", capacity=60,
                        type="theory", home_dept=DEPT)
    lab = Room.objects.create(code="RL1", name="Lab", capacity=30,
                              type="lab", home_dept=DEPT)
    RoomWindow.objects.create(room=lab, days=[0, 1, 2, 3, 4], start="11:00",
                              end="17:30", applies_to="MOCK:freshers", source="MOCK",
                              department=DEPT, semester=SEM)
    Section.objects.create(code="RA1", semester=SEM, department=DEPT)
    Session.objects.create(code="RS1", course="Theory", duration_min=60,
                           section_ids=["RA1"], combined_strength=30, dept=DEPT)
    Session.objects.create(code="RS2", course="Lab", duration_min=120,
                           section_ids=["RA1"], combined_strength=30, dept=DEPT,
                           required_room_type="lab", windows_group="freshers")


def _run(*args, out=None):
    stream = io.StringIO()
    call_command("rehearse_week", *args, stdout=stream)
    return stream.getvalue()


def test_rehearsal_publishes_and_reads_back_through_the_api(tiny_week, tmp_path):
    output = _run("--semester", SEM, "--department", DEPT, "--out", str(tmp_path))
    version = TimetableVersion.objects.get(semester=SEM, department=DEPT)
    assert version.state == "archived", "verification archives the rehearsal by default"
    assert version.assignments.count() == 2
    assert "published" in output and "snapshot match=True" in output
    assert "ERP API: 2 assignment(s)" in output
    assert "archived after verification" in output

    report = json.loads((tmp_path / "report.json").read_text())
    assert report["placed"] == 2 and report["checked_state"] == "published"
    assert report["state"] == "archived" and report["cleanup"]
    assert report["api"] == {"version_listed": True, "assignments": 2, "match": True}
    assert report["exports"]["ics_events"] == 2
    assert report["exports"]["csv_rows"] == 2
    assert (tmp_path / "week.csv").exists() and (tmp_path / "week.ics").exists()

    token = ApiToken.objects.get(label__startswith="rehearsal-")
    assert token.revoked_at is not None, "the temporary ERP token is revoked"


def test_keep_published_leaves_the_snapshot_live(tiny_week):
    _run("--semester", SEM, "--department", DEPT, "--keep-published")
    assert TimetableVersion.objects.get(semester=SEM, department=DEPT).state == "published"


def test_rehearsal_is_repeatable_and_supersedes_its_predecessor(tiny_week):
    _run("--semester", SEM, "--department", DEPT)
    first = TimetableVersion.objects.get(semester=SEM, department=DEPT)
    _run("--semester", SEM, "--department", DEPT)
    versions = TimetableVersion.objects.filter(semester=SEM, department=DEPT)
    assert versions.count() == 2
    assert set(versions.values_list("state", flat=True)) == {"archived"}
    assert first.pk in set(versions.values_list("pk", flat=True))


def test_real_semester_is_refused(tiny_week):
    with pytest.raises(CommandError, match="rehearsal-"):
        _run("--semester", "2026-ODD", "--department", DEPT)
    assert not TimetableVersion.objects.filter(semester="2026-ODD").exists()


def test_unknown_department_is_refused(tiny_week):
    with pytest.raises(CommandError, match="no sessions stored"):
        _run("--semester", SEM, "--department", "NOPE")


def test_active_webhooks_block_a_rehearsal_publish(tiny_week):
    WebhookEndpoint.objects.create(label="erp", url="https://hooks.example.edu/x", active=True)
    with pytest.raises(CommandError, match="--allow-webhooks"):
        _run("--semester", SEM, "--department", DEPT)
    assert not TimetableVersion.objects.filter(semester=SEM).exists()
