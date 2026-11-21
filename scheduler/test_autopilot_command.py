"""B2 — the publish-day autopilot command (evidence-only).

Autopilot makes the weekly preparation cycle mechanical: per published
department, a fresh draft is minted and solved with the published version's
engine + weights, the lint and scorecard run read-only, and HODs get an inbox
receipt with the draft link. It never publishes, refuses under read-only
mode, and skips departments without a live snapshot.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse

from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_notify import Notification
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "B2-"
DEPT = PREFIX + "DEPT"


def _hod(username):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="hod")[0])
    user.save()
    AppUser.objects.create(name=username, role="hod", user=user, department=DEPT)
    return user


def _published_world():
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Section.objects.get_or_create(code=PREFIX + "A", semester=PREFIX + "SEM",
                                  defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": PREFIX + "Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One", "dept": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S2", defaults={
        "course": PREFIX + "Physics", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof Two", "dept": DEPT})
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                              department=DEPT, state="draft")
    for session_id, day, start in ((PREFIX + "S1", 0, "09:00"), (PREFIX + "S2", 1, "09:00")):
        Assignment.objects.create(version=version, session_id=session_id, day=day,
                                  start=start, end=f"{int(start[:2]) + 1:02d}{start[2:]}",
                                  room_id=PREFIX + "HALL")
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    version.refresh_from_db()
    return version


def test_autopilot_mints_solved_draft_and_notifies_hods(capsys):
    version = _published_world()
    hod = _hod(PREFIX + "hod")

    call_command("autopilot_week")

    out = capsys.readouterr().out
    assert DEPT in out and "scorecard" in out
    draft = TimetableVersion.objects.filter(state="draft", department=DEPT).get()
    assert draft.assignments.count() == 2  # solved from the same registry
    assert draft.engine == version.engine
    receipt = Notification.objects.filter(user=hod, event_type="autopilot").get()
    assert "Autopilot draft ready" in receipt.title
    assert reverse("ui:publish_page") in receipt.url
    version.refresh_from_db()
    assert version.state == "published"  # never publishes
    assert version.assignments.count() == 2  # live rows untouched


def test_dry_run_creates_nothing(capsys):
    _published_world()
    _hod(PREFIX + "hod2")
    call_command("autopilot_week", "--dry-run")
    out = capsys.readouterr().out
    assert "would mint a draft" in out
    assert TimetableVersion.objects.filter(state="draft").count() == 0
    assert Notification.objects.count() == 0


def test_no_notify_flag_skips_the_inbox():
    _published_world()
    _hod(PREFIX + "hod3")
    call_command("autopilot_week", "--no-notify")
    assert TimetableVersion.objects.filter(state="draft").count() == 1
    assert Notification.objects.count() == 0


def test_department_without_published_snapshot_is_refused():
    _published_world()
    with pytest.raises(CommandError):
        call_command("autopilot_week", department=["NOPE-DEPT"])


def test_no_published_snapshot_at_all_is_refused():
    with pytest.raises(CommandError):
        call_command("autopilot_week")


def test_read_only_mode_refuses(settings):
    _published_world()
    settings.SCHED_READ_ONLY = True
    with pytest.raises(CommandError):
        call_command("autopilot_week")
    assert TimetableVersion.objects.filter(state="draft").count() == 0


def test_second_run_mints_a_fresh_draft():
    _published_world()
    _hod(PREFIX + "hod4")
    call_command("autopilot_week")
    call_command("autopilot_week")
    assert TimetableVersion.objects.filter(state="draft", department=DEPT).count() == 2
