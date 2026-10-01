"""A4 S5 verify — the tool surface cannot write a timetable."""

from __future__ import annotations

from ai import tools


def test_no_tool_can_write_the_timetable():
    assert tools.names()
    for name in tools.names():
        assert tools.spec(name)["writes_timetable"] is False, name
    assert not [name for name in tools.names() if any(word in name for word in tools.FORBIDDEN_TOOL_WORDS)]


def test_every_spec_is_complete_and_promptable():
    for name in tools.names():
        spec = tools.spec(name)
        assert set(spec) == {"kind", "writes_timetable", "summary", "args"}, name
        assert spec["kind"] in ("read", "proposal"), name
        assert spec["summary"].strip(), name
        for arg, declared in spec["args"].items():
            assert declared["type"] in ("str", "int", "day", "hhmm", "list", "dict"), (name, arg)
    described = tools.describe()
    assert len(described) == len(tools.names())
    for name in tools.names():
        assert any(line.startswith(name) for line in described), name


def test_valid_calls_are_accepted():
    assert tools.validate_tool_call("propose_move", {"teacher": "t-rao", "day": 2, "start": "09:30"})["ok"]
    assert tools.validate_tool_call("check_clash", {"session_id": "s1", "day": 0, "start": "08:00", "duration_min": 90})["ok"]
    assert tools.validate_tool_call("list_rooms", {})["ok"]
    assert tools.validate_tool_call("list_rooms", {"room_type": "lab"})["ok"]


def test_unknown_tools_and_arguments_are_rejected():
    unknown = tools.validate_tool_call("publish_timetable", {})
    assert not unknown["ok"] and unknown["tool"] is None and "unknown tool" in unknown["problems"][0]
    assert not tools.validate_tool_call("list_rooms", {"colour": "blue"})["ok"]


def test_required_arguments_and_types_are_enforced():
    assert not tools.validate_tool_call("propose_move", {})["ok"]
    assert not tools.validate_tool_call("check_clash", {"session_id": "s1", "day": 9, "start": "08:00", "duration_min": 90})["ok"]
    assert not tools.validate_tool_call("check_clash", {"session_id": "s1", "day": 0, "start": "8am", "duration_min": 90})["ok"]
    assert not tools.validate_tool_call("check_clash", {"session_id": "s1", "day": 0, "start": "08:00", "duration_min": "90"})["ok"]


def test_slot_values_are_policed_not_passed_through():
    base = {"session_id": "s1", "day": 0, "start": "08:00", "duration_min": 90}
    assert not tools.validate_tool_call("check_clash", {**base, "start": "09:15"})["ok"], "off the half-hour grid"
    assert not tools.validate_tool_call("check_clash", {**base, "start": "18:30"})["ok"], "past the scheduling day"
    assert not tools.validate_tool_call("check_clash", {**base, "duration_min": 15})["ok"]
    assert not tools.validate_tool_call("list_rooms", {"room_type": "studio"})["ok"]


def test_the_conflict_code_vocabulary_is_not_duplicated_in_this_lane():
    """Codes arrive as data from the solver, so A4 cannot drift out of sync."""
    source = (tools.__file__ or "")
    text = open(source).read()
    for code in ("teacher_overlap", "section_overlap", "room_overlap", "capacity_exceeded"):
        assert code not in text, code
