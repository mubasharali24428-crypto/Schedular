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
from scheduler.models_windows import RoomWindow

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


# --- slot availability + catalogue digest -------------------------------------


def _availability_world():
    """A theory and a lab room; Asha teaches Python Wednesday 11:00 in A."""
    room_a = Room.objects.create(code="AV-A", name="Availability A", capacity=40, type="theory")
    Room.objects.create(code="AV-B", name="Availability B", capacity=40, type="theory")
    taught = Session.objects.create(code="AV-PY", course="Python Programming",
                                    duration_min=60, combined_strength=20,
                                    section_ids=["S-AV"], dept="CSE", teacher="Asha")
    Session.objects.create(code="AV-DB", course="Databases", duration_min=60,
                           combined_strength=20, section_ids=["S-AV"], dept="CSE",
                           teacher="Bilal")
    Session.objects.create(code="AV-DS", course="Data Structures", duration_min=60,
                           combined_strength=20, section_ids=["S-AV"], dept="CSE",
                           teacher="Asha")
    version = TimetableVersion.objects.create(semester="F24", department="CSE")
    Assignment.objects.create(version=version, session_id=taught.code, room_id=room_a.code,
                              day=2, start="11:00", end="12:00")
    version.state = "published"
    version.save(update_fields=["state"])


@pytest.mark.parametrize("text,expected", [
    ("Is a room free on Wednesday 11:00 am?", (2, "11:00", 60, True)),
    ("wed 2:30pm for 90 min", (2, "14:30", 90, False)),
    ("monday at 9am", (0, "09:00", 60, True)),
    ("11:00 tomorrow", None),
    ("on Monday", None),
    ("What is room utilisation like?", None),
])
def test_parse_slot(text, expected):
    assert engine_bridge.parse_slot(text) == expected


def test_availability_question_is_detected(admin):
    assert engine_bridge.detect(
        "Is there any slot of room and teacher that can teach python on wednesday 11:00 am?"
    ) == "availability"


def test_availability_answer_separates_free_rooms_and_teachers(admin):
    _availability_world()
    result = engine_bridge.answer(
        admin, "Is there a room and teacher free for python on Wednesday 11:00 am?")
    assert result["kind"] == "availability"
    facts = result["facts"]
    assert facts["slot"]["day"] == "Wed" and facts["slot"]["start"] == "11:00"
    assert facts["rooms_free"] == 1 and facts["free_rooms"] == ["AV-B"]
    assert facts["teachers_free"] == 1 and facts["free_teachers"] == ["Bilal"]
    assert facts["busy_teachers"] == ["Asha"]
    assert facts["course_matches"][0]["course"] == "Python Programming"
    assert "Wed 11:00" in facts["course_matches"][0]["placed"]
    assert "AV-A" in facts["course_matches"][0]["placed"]
    assert result["spec"]["kind"] == "stat"
    assert "1 of 2 rooms free" in result["summary"]
    # The published snapshot is sparse, and the answer must say so instead of
    # presenting a near-empty week as the whole truth.
    assert facts["published_placements"] == 1 and facts["visible_sessions"] == 3
    assert "only 1 placed blocks for 3 visible sessions" in result["summary"]


def test_digest_lists_the_real_catalogue(admin):
    _availability_world()
    draft = TimetableVersion.objects.create(semester="F24", department="CSE", state="draft")
    Assignment.objects.create(version=draft, session_id="AV-DB", room_id="AV-B",
                              day=1, start="09:00", end="10:00")
    text = engine_bridge.data_digest(admin)
    assert "DATA DIGEST" in text
    assert "AV-A · Availability A · theory · 40" in text
    assert "Python Programming" in text
    assert "Asha" in text
    assert "published snapshot: F24/CSE" in text
    assert "newest draft: F24/CSE (1 placement rows" in text


def test_day_only_question_is_availability(admin):
    text = "which slots are avaiable on the wednesdays and in which rooms"
    assert engine_bridge.parse_day(text) == 2
    assert engine_bridge.detect(text) == "availability"


def test_day_only_answer_lists_free_time_per_room(admin):
    _availability_world()
    result = engine_bridge.answer(
        admin, "which slots are available on wednesday and in which rooms?")
    assert result["kind"] == "availability"
    facts = result["facts"]
    assert facts["day"] == "Wed"
    assert facts["published_blocks_that_day"] == 1
    assert facts["rooms_with_free_time"] == 2
    by_room = {row["room"]: row["free"] for row in facts["free_slots"]}
    assert by_room["AV-A"] == "08:00–11:00 · 12:00–18:00"   # 11:00-12:00 is booked
    assert by_room["AV-B"] == "08:00–18:00"
    patterns = {row["free"]: row["rooms"] for row in facts["free_patterns"]}
    assert patterns["08:00–18:00"] == 1
    assert result["spec"]["title"] == "Availability · Wed"
    assert "rooms have free time" in result["summary"]


def test_overlapping_windows_merge_before_reporting_free_time():
    room = Room.objects.create(code="AV-W", capacity=30, type="lab")
    RoomWindow.objects.create(room=room, days=[2], start="11:00", end="14:00",
                              applies_to="MOCK:freshers")
    RoomWindow.objects.create(room=room, days=[2], start="11:00", end="17:00",
                              applies_to="MOCK:seniors")
    room = Room.objects.prefetch_related("window_rows").get(pk=room.pk)
    assert engine_bridge._free_intervals(room, 2, []) == [("11:00", "17:00")]


# --- printable range availability ---------------------------------------------


def test_parse_day_range():
    assert engine_bridge.parse_day_range("from monday to wednesday") == (0, 2)
    assert engine_bridge.parse_day_range("monday through friday") == (0, 4)
    assert engine_bridge.parse_day_range("wednesday to monday") == (0, 2)
    assert engine_bridge.parse_day_range("mon-wed") == (0, 2)
    assert engine_bridge.parse_day_range("monday") is None


def test_printable_schedule_question_is_availability(admin):
    text = ("can you generate a schedule of the available rooms on the week from monday "
            "to wednesday and gave the schedule so that i can print it out")
    assert engine_bridge.detect(text) == "availability"


def test_range_answer_has_a_print_url_and_per_day_counts(admin):
    _availability_world()
    result = engine_bridge.answer(
        admin, "generate a schedule of the available rooms from monday to wednesday so I can print it")
    facts = result["facts"]
    assert facts["days"] == ["Mon", "Tue", "Wed"]
    assert facts["print_url"].startswith("/assistant/availability/print/?from=0&to=2")
    assert result["spec"]["print_url"] == facts["print_url"]
    by_day = {row["day"]: row["rooms_free"] for row in facts["day_stats"]}
    assert by_day == {"Mon": 2, "Tue": 2, "Wed": 2}
    assert facts["print_url"] in result["summary"]


def test_range_schedule_table_matches_the_print_view_numbers(admin):
    _availability_world()
    schedule = engine_bridge.range_schedule(admin, 0, 2)
    cells = {row["code"]: row["cells"] for row in schedule["rooms"]}
    assert cells["AV-A"][2] == "08:00–11:00 · 12:00–18:00"
    assert cells["AV-B"][2] == "08:00–18:00"
    assert schedule["days"][2] == {"index": 2, "label": "Wed"}
