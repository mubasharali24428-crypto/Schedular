"""B3 — the department onboarding pipeline command.

One command from a CSV folder to a reviewable draft: strict dry-run first
(any rejection stops the line before anything is written), then --apply
imports, solves, lints, scorecards, and prints the human-inputs checklist.
Never publishes.
"""
from __future__ import annotations

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db

FIXTURES = "fixtures/pilot_rehearsal"
SEM = "2026-ODD"
DEPT = "CSE"


def test_dry_run_reports_and_writes_nothing(capsys):
    call_command("onboard_department", "--dir", FIXTURES, "--department", DEPT)
    out = capsys.readouterr().out
    assert "rooms: " in out and "sessions: " in out
    assert "0 rejected" in out
    assert "dry-run clean" in out
    assert Room.objects.count() == 0
    assert Session.objects.count() == 0
    assert TimetableVersion.objects.count() == 0


def test_missing_dir_refuses():
    with pytest.raises(CommandError):
        call_command("onboard_department", "--dir", "/nonexistent", "--department", DEPT)


def test_missing_sessions_csv_refuses(tmp_path):
    (tmp_path / "rooms.csv").write_text("room_id,erp_id,capacity,type,home_dept,windows\n")
    with pytest.raises(CommandError):
        call_command("onboard_department", "--dir", str(tmp_path), "--department", DEPT)


def test_apply_requires_semester():
    with pytest.raises(CommandError):
        call_command("onboard_department", "--dir", FIXTURES, "--department", DEPT, "--apply")


def _bad_rooms(tmp_path):
    """A rooms CSV whose second row cannot import (missing capacity)."""
    src = "fixtures/pilot_rehearsal/rooms.csv"
    rows = open(src).read().splitlines()
    header, first = rows[0], rows[1]
    (tmp_path / "rooms.csv").write_text(f"{header}\n{first}\nR999,,notanumber,theory,CSE,\n")
    (tmp_path / "sessions.csv").write_text("fixtures placeholder")


def test_rejection_stops_the_line_before_any_write(tmp_path):
    _bad_rooms(tmp_path)
    # rooms.csv alone rejects: the command must die in the dry-run stage.
    with pytest.raises(CommandError):
        call_command("onboard_department", "--dir", str(tmp_path), "--department", DEPT)
    assert Room.objects.count() == 0


def test_apply_imports_solves_lints_and_prints_the_checklist(capsys):
    call_command("onboard_department", "--dir", FIXTURES, "--department", DEPT,
                 "--semester", SEM, "--apply")
    out = capsys.readouterr().out
    assert "applied" in out
    assert f"draft #" in out and "placed " in out and "scorecard" in out
    assert "go/no-go checklist" in out and "signed go/no-go" in out
    assert "onboarding complete" in out
    assert Room.objects.filter(home_dept=DEPT).count() > 0
    draft = TimetableVersion.objects.filter(state="draft", department=DEPT).get()
    assert draft.assignments.count() > 0
    assert AuditLog.objects.filter(action="department_onboarding",
                                   entity_id=str(draft.pk)).exists()
    # Never publishes; the live published set is untouched (empty here).
    assert TimetableVersion.objects.filter(state="published").count() == 0


def test_no_solve_flag_imports_without_a_draft():
    call_command("onboard_department", "--dir", FIXTURES, "--department", DEPT,
                 "--semester", SEM, "--apply", "--no-solve")
    assert Room.objects.count() > 0
    assert TimetableVersion.objects.count() == 0
