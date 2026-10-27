"""Engine bridge: natural-language topic -> real engine call -> facts + chart.

These tests pin the two promises that matter: the numbers come from the engine
(snapshot or dry run), and the bridge never writes.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User

from scheduler import engine_bridge
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return User.objects.create_superuser("bridge-admin", password="test")


def _publish():
    for code in ("BR1", "BR2"):
        Room.objects.get_or_create(code=code, defaults={"capacity": 40, "type": "theory"})
    version = TimetableVersion.objects.create(semester="F24", department="CSE")
    for i, room in enumerate(("BR1", "BR2")):
        Session.objects.create(code=f"BR-{i}", course=f"Course {i}", duration_min=60,
                               combined_strength=20, section_ids=["S-1"], dept="CSE")
        Assignment.objects.create(version=version, session_id=f"BR-{i}", room_id=room,
                                  day=i, start="09:00", end="10:00")
    version.state = "published"
    version.save(update_fields=["state"])
    return version


@pytest.mark.parametrize("question,kind", [
    ("Are there any clash double-bookings in the week?", "clashes"),
    ("What is room utilisation like?", "utilisation"),
    ("Which rooms are busy?", "utilisation"),
    ("Where is spare capacity?", "capacity"),
    ("Show me the week grid", "grid"),
    ("Generate a timetable for next week", "solve"),
    ("Please rebuild the schedule", "solve"),
    ("How do I handle a teacher absence?", None),
    ("What does the publish button do?", None),
])
def test_detect_topics(question, kind):
    assert engine_bridge.detect(question) == kind


def test_utilisation_answer_uses_the_published_snapshot(admin):
    _publish()
    result = engine_bridge.answer(admin, "What is room utilisation like?")
    assert result["kind"] == "utilisation"
    assert result["label"] == "F24/CSE"
    assert result["spec"]["kind"] == "bar"
    assert {row["label"] for row in result["spec"]["rows"]} == {"BR1", "BR2"}
    assert result["facts"]["rooms_total"] == 2
    assert "F24/CSE" in result["summary"]


def test_capacity_and_clash_answers(admin):
    _publish()
    capacity = engine_bridge.answer(admin, "Where is spare capacity?")
    assert capacity["spec"]["title"] == "Capacity balance"
    assert "Most spare capacity" in capacity["summary"]

    clashes = engine_bridge.answer(admin, "Any double bookings?")
    assert clashes["spec"]["kind"] == "stat"
    stats = {row["label"]: row["value"] for row in clashes["spec"]["stats"]}
    assert stats["Double-bookings"] == "0"


def test_no_snapshot_says_so_instead_of_inventing_numbers(admin):
    result = engine_bridge.answer(admin, "What is room utilisation like?")
    assert result["spec"] is None
    assert "Nothing is published yet" in result["summary"]


def test_solve_is_a_dry_run_and_writes_nothing(admin):
    Room.objects.create(code="BR9", name="Bridge Room", capacity=40, type="theory")
    Session.objects.create(code="BR-S", course="Dry Run 101", duration_min=60,
                           combined_strength=20, section_ids=["S-9"], dept="CSE")
    versions, assignments = TimetableVersion.objects.count(), Assignment.objects.count()

    result = engine_bridge.answer(admin, "Generate a timetable for this week")

    assert result["kind"] == "solve"
    assert result["facts"]["saved"] is False
    assert result["facts"]["sessions"] == 1
    assert result["facts"]["sessions_placed"] == 1
    assert result["spec"]["title"] == "Dry-run room utilisation"
    assert "Nothing was saved" in result["summary"]
    assert TimetableVersion.objects.count() == versions
    assert Assignment.objects.count() == assignments


def test_context_states_the_no_write_rule(admin):
    _publish()
    result = engine_bridge.answer(admin, "What is room utilisation like?")
    text = engine_bridge.context(result)
    assert "ENGINE RESULT" in text and "F24/CSE" in text
    assert "did NOT change the timetable" in text
    assert "Do not claim anything was saved" in text


def test_unknown_question_returns_none(admin):
    assert engine_bridge.answer(admin, "Hello, how are you?") is None
