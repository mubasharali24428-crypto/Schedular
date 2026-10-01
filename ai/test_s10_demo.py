"""A4 S10 verify — the frozen demos reproduce, and the pipeline holds its rules."""

from __future__ import annotations

from ai import demo, prompts

DAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def minutes(hhmm: str) -> int:
    hour, minute = hhmm.split(":")
    return int(hour) * 60 + int(minute)


def test_every_demo_is_frozen_and_reproduces():
    assert demo.drift() == {}
    for name in demo.SAMPLES:
        assert demo.path_for(name).exists(), name
        assert demo.dump(demo.sample_for(name)) == demo.dump(demo.load(name)), name


def test_pipeline_demos_validate_and_place_everything_they_imported():
    for name in ("csv-messy", "doc-pasted"):
        payload = demo.load(name)
        assert payload["validation"] == {"ok": True, "problems": []}, name
        assert len(payload["result"]["assignments"]) == payload["request"]["frozen_sessions"], name


def test_room_type_and_windows_are_respected_even_by_the_stub():
    """Regression: the first frozen demo put a theory class in a lab room, because the
    stub only saw the frozen sessions without `required_room_type`. The merge fixed it."""
    payload = demo.load("csv-messy")
    assignments = {a["session_id"]: a for a in payload["result"]["assignments"]}
    rooms = {room["id"]: room for room in demo.ROOMS}
    extras = payload["confirm"]["extras"]
    assert assignments, "the demo must place something"
    for session_id, assignment in assignments.items():
        room = rooms[assignment["room_id"]]
        required = extras.get(session_id, {}).get("required_room_type")
        if required:
            assert room["type"] == required, (session_id, room["type"])
        if room.get("windows"):
            inside = any(
                assignment["day"] in [DAY_NAMES.index(d[:3].lower()) if isinstance(d, str) else d for d in window["days"]]
                and minutes(window["start"]) <= minutes(assignment["start"])
                and minutes(assignment["end"]) <= minutes(window["end"])
                for window in room["windows"]
            )
            assert inside, (session_id, assignment)


def test_the_merge_is_reported_rather_than_hidden():
    payload = demo.load("csv-messy")
    assert payload["request"]["provisional_fields"], "unstamped fields must be visible in the golden"
    assert payload["request"]["sessions"] == payload["request"]["frozen_sessions"]
    assert any("provisional" in line for line in payload["answer"].splitlines())


def test_every_answer_carries_the_mock_disclaimer():
    for name in ("csv-messy", "doc-pasted", "model-offline"):
        assert prompts.MOCK_DISCLAIMER in demo.load(name)["answer"], name


def test_the_flagged_row_stays_blocked_in_the_frozen_demo():
    payload = demo.load("doc-pasted")
    assert payload["confirm"]["blocked"] == [{"index": 2, "reason": "row is flagged; needs an explicit accept or reject"}]
    assert "ing-3" not in payload["confirm"]["sessions"]


def test_the_offline_demo_is_an_honest_failure():
    payload = demo.load("model-offline")
    assert payload["fallback"]["ok"] is False
    assert "Nothing has been imported" in payload["answer"]
    for forbidden in ("assignments", "rows", "score"):
        assert forbidden not in payload["fallback"], forbidden


def test_the_demo_is_deterministic():
    for name in ("csv-messy", "doc-pasted"):
        assert demo.sample_for(name) == demo.sample_for(name), name
