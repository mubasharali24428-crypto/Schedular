"""A4 P59 verify — assistant read/explain tools: pure, deterministic, never writes."""

from copy import deepcopy

from ai import tools

ROWS = [
    {"session_id": "s1", "teacher": "t-rao", "day": 0, "start": "08:00", "end": "09:30", "room_id": "r1"},
    {"session_id": "s2", "teacher": "t-iyer", "day": 0, "start": "11:00", "end": "12:30", "room_id": "lab1"},
    {"session_id": "s3", "teacher": "t-rao", "day": 2, "start": "14:30", "end": "16:00", "room_id": "lab1"},
]
ROOMS = [
    {"id": "r1", "type": "theory", "home_dept": "CSE"},
    {"id": "lab1", "type": "lab", "home_dept": "CSE",
     "windows": [{"days": (0,), "start": "11:00", "end": "14:00", "applies_to": "MOCK:freshers"}]},
]
REQUEST = {"sessions": [
    {"id": "s2", "course": "CS102 Lab", "required_room_type": "lab", "windows_group": "freshers", "dept": "CSE"},
    {"id": "s3", "course": "MA101", "required_room_type": "theory", "windows_group": "freshers", "dept": "MATH"},
], "rooms": ROOMS}


def test_query_filters_each_facet_combines_and_empty():
    assert [r["session_id"] for r in tools.query_timetable(ROWS, teacher="t-rao")] == ["s1", "s3"]
    assert [r["session_id"] for r in tools.query_timetable(ROWS, day=0)] == ["s1", "s2"]
    assert [r["session_id"] for r in tools.query_timetable(ROWS, room="lab1")] == ["s2", "s3"]
    assert [r["session_id"] for r in tools.query_timetable(ROWS, teacher="t-rao", day=2, room="lab1")] == ["s3"]
    assert tools.query_timetable(ROWS, teacher="t-nobody") == tools.query_timetable(ROWS, teacher="t-rao", day=0, room="lab1") == []


def test_explain_cites_type_window_and_home_dept():
    lab = tools.explain_placement(ROWS[1], REQUEST)
    assert "lab" in lab and "freshers" in lab and "home department (CSE)" in lab
    assert tools.explain_placement(ROWS[1], REQUEST) == lab, "deterministic template"
    assert "outside its home department" in tools.explain_placement(ROWS[2], REQUEST)


def test_explain_bad_input_returns_a_message_never_raises():
    bad = [None, {}, {"session_id": "s9", "day": 0, "start": "08:00", "end": "09:00", "room_id": "r1"},
           {"session_id": "s1", "day": 0, "start": "08:00", "end": "09:00", "room_id": "r9"}]
    for row in bad:
        assert tools.explain_placement(row, REQUEST).startswith("I cannot explain")
    assert tools.explain_placement(ROWS[0], None).startswith("I cannot explain")


def test_free_slot_finds_gap_honors_duration_type_and_empty_day():
    free = tools.find_free_slot(ROWS, ROOMS, 60, day=0, room_type="theory")
    assert {"day": 0, "room_id": "r1", "start": "09:30", "end": "10:30"} in free
    assert not [c for c in free if c["room_id"] == "r1" and c["start"] in ("08:00", "08:30", "09:00")]
    assert all(c["room_id"] == "lab1" for c in tools.find_free_slot(ROWS, ROOMS, 60, day=0, room_type="lab"))
    assert {"day": 0, "room_id": "r1", "start": "16:00", "end": "18:00"} in tools.find_free_slot(ROWS, ROOMS, 120, day=0)
    assert tools.find_free_slot(ROWS, ROOMS, 45, day=0) == [], "off-grid duration"
    empty = tools.find_free_slot([], ROOMS, 60, day=1)
    assert len(empty) == 38 and empty[0] == {"day": 1, "room_id": "r1", "start": "08:00", "end": "09:00"}


def test_tools_are_pure_inputs_unchanged():
    rows, rooms, request = deepcopy(ROWS), deepcopy(ROOMS), deepcopy(REQUEST)
    tools.query_timetable(rows, teacher="t-rao")
    tools.explain_placement(rows[1], request)
    tools.find_free_slot(rows, rooms, 60)
    assert (rows, rooms, request) == (ROWS, ROOMS, REQUEST)
