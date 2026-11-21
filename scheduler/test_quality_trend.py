"""D1 — quality-trend telemetry.

Every publish records a snapshot inside the publish transaction; the trend
command prints the series, backfills the first point when the feature is new,
and alerts (exit 1) on a score drop beyond the threshold between the two
latest non-blocked publishes.
"""
from __future__ import annotations

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from scheduler import services
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_power import QualitySnapshot
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "D1-"
DEPT = PREFIX + "DEPT"
SEM = PREFIX + "SEM"


@pytest.fixture
def world():
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Section.objects.get_or_create(code=PREFIX + "A", semester=SEM,
                                  defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": PREFIX + "Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One", "dept": DEPT})
    version = TimetableVersion.objects.create(semester=SEM, department=DEPT, state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    return version


def _publish(version):
    TimetableVersion.objects.filter(pk=version.pk).update(state="draft")
    version.refresh_from_db()
    return services.publish_version(version.pk)


def test_publish_records_a_quality_snapshot(world):
    _publish(world)
    snapshot = QualitySnapshot.objects.get(department=DEPT)
    assert snapshot.score == 100  # placed, no warnings, nothing to honor
    assert snapshot.blocked is False
    assert snapshot.coverage == 1


def test_rolled_back_publish_leaves_no_snapshot(world, monkeypatch):
    """The snapshot rides the publish transaction: a failure after the record
    call rolls the point back with everything else."""
    import scheduler.services as svc
    _publish(world)
    assert QualitySnapshot.objects.count() == 1
    # A second publish of the same draft would replay; force a validation
    # failure on a fresh draft instead: empty draft fails coverage-free publish
    # only if hard violations exist — craft one via a direct call instead.
    monkeypatch.setattr(svc, "dispatch_publish_event", lambda event: None)
    draft = TimetableVersion.objects.create(semester=SEM, department=DEPT, state="draft")
    Assignment.objects.create(version=draft, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00",
                              room_id=PREFIX + "GHOST")  # unknown room = hard violation
    with pytest.raises(services.DomainError):
        services.publish_version(draft.pk)
    assert QualitySnapshot.objects.count() == 1  # the failed publish left nothing


def test_standalone_record_and_trend(world):
    _publish(world)
    trend = services.quality_trend(DEPT, SEM)
    assert len(trend["rows"]) == 1
    assert trend["delta"] is None
    draft = TimetableVersion.objects.create(semester=SEM, department=DEPT, state="draft")
    Assignment.objects.create(version=draft, session_id=PREFIX + "S1", day=1,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    services.publish_version(draft.pk)
    trend = services.quality_trend(DEPT, SEM)
    assert len(trend["rows"]) == 2
    assert trend["delta"] == 0  # same healthy layout, different day


def test_trend_command_prints_series(world, capsys):
    _publish(world)
    call_command("quality_trend", department=DEPT, semester=SEM)
    out = capsys.readouterr().out
    assert "score 100" in out and "latest delta" in out and "quality trend OK" in out


def test_trend_command_backfills_from_the_live_snapshot(world, capsys):
    _publish(world)
    QualitySnapshot.objects.all().delete()  # a term older than the feature
    call_command("quality_trend", department=DEPT, semester=SEM)
    out = capsys.readouterr().out
    assert "backfilled first point" in out
    assert QualitySnapshot.objects.count() == 1


def test_trend_command_alerts_on_a_regression(world, capsys):
    draft = TimetableVersion.objects.create(semester=SEM, department=DEPT, state="draft")
    Assignment.objects.create(version=draft, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    services.publish_version(draft.pk)
    QualitySnapshot.objects.all().delete()
    QualitySnapshot.objects.create(version=draft, semester=SEM, department=DEPT,
                                   score=100, coverage=1)
    QualitySnapshot.objects.create(version=draft, semester=SEM, department=DEPT,
                                   score=40, coverage=1)
    with pytest.raises(SystemExit, match="QUALITY REGRESSION"):
        call_command("quality_trend", department=DEPT, semester=SEM, alert_threshold=10)


def test_no_data_refuses():
    with pytest.raises(CommandError):
        call_command("quality_trend", department="NOWHERE")
