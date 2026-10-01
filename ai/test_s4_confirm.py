"""A4 S4 verify — preview attribution, confirm gating, no silent imports."""

from __future__ import annotations

from ai import fixtures
from ai.confirm import FROZEN_SESSION_KEYS, block_reason, build_preview, confirm, solver_request
from ai.ingest import extract_csv


def preview_of(name: str, decisions=None):
    return build_preview(extract_csv(fixtures.text_of(name)), source_label=name)


def test_preview_attributes_each_flag_to_its_row():
    preview = preview_of("csv-messy")
    flagged = {entry["index"]: {flag["code"] for flag in entry["flags"]} for entry in preview["rows"]}
    assert flagged[0] == set()
    assert flagged[1] == {"missing_strength"}
    assert flagged[2] == {"missing_teacher", "duration_out_of_range"}
    assert flagged[3] == set()
    assert preview["counts"] == {"total": 4, "clean": 2, "needs_review": 2}


def test_clean_rows_are_imported_and_flagged_rows_are_not():
    confirmed = confirm(preview_of("csv-messy"))
    assert [s["id"] for s in confirmed["sessions"]] == ["ing-1", "ing-4"]
    assert [entry["index"] for entry in confirmed["blocked"]] == [1, 2]
    assert confirmed["rejected"] == []


def test_an_explicit_accept_cannot_push_an_impossible_row_through():
    confirmed = confirm(preview_of("csv-messy"), {1: "accept", 2: "accept"})
    assert [s["id"] for s in confirmed["sessions"]] == ["ing-1", "ing-4"]
    reasons = {entry["index"]: entry["reason"] for entry in confirmed["blocked"]}
    assert "group size missing" in reasons[1]
    assert "outside 60-180" in reasons[2]  # 45-minute block violates the frozen shape


def test_edits_can_repair_a_row_and_then_it_imports():
    confirmed = confirm(preview_of("csv-messy"), {1: {"edit": {"strength": 60}}})
    session = next(s for s in confirmed["sessions"] if s["id"] == "ing-2")
    assert session["combined_strength"] == 60
    assert session["section_ids"] == ["CSE-A"]


def test_rejecting_a_row_is_recorded_and_imports_nothing():
    confirmed = confirm(preview_of("csv-basic"), {0: "reject"})
    assert confirmed["rejected"] == [0]
    assert "ing-1" not in [s["id"] for s in confirmed["sessions"]]


def test_sessions_hold_only_frozen_keys_and_extras_hold_the_rest():
    confirmed = confirm(preview_of("csv-basic"))
    for session in confirmed["sessions"]:
        assert tuple(session) == FROZEN_SESSION_KEYS, session
    assert confirmed["extras"]["ing-1"] == {"teacher_id": "t-rao", "required_room_type": "theory", "dept": "CSE"}
    assert any("unstamped field(s)" in note and "teacher_id" in note for note in confirmed["notes"])


def test_a_two_column_export_produces_no_extras_and_no_pending_fields():
    text = "course,section,strength,duration\nCS601,CSE-D,45,60\n"
    confirmed = confirm(build_preview(extract_csv(text)))
    assert confirmed["extras"] == {}
    assert not any("unstamped" in note for note in confirmed["notes"])


def test_block_reasons_cover_the_frozen_shape_constraints():
    assert block_reason({"course": "X", "section": "A", "strength": 10, "duration_min": 60}) is None
    assert "no section" in block_reason({"course": "X", "section": None, "strength": 10, "duration_min": 60})
    assert block_reason({"course": "X", "section": "A", "strength": None, "duration_min": 60})


def test_solver_request_carries_only_confirmed_sessions():
    confirmed = confirm(preview_of("csv-basic"))
    request = solver_request(confirmed, rooms=[{"id": "r1"}])
    assert set(request) == {"sessions", "rooms", "change_requests"}
    assert len(request["sessions"]) == len(confirmed["sessions"]) == 4


def test_preview_carries_the_mock_disclaimer_from_s8():
    """S4 shipped the preview with `disclaimer: None`; S8 filled it in, and confirm
    still refuses a preview that has none."""
    preview = preview_of("csv-basic")
    assert preview["disclaimer"]
    assert not any("MOCK disclaimer" in note for note in confirm(preview)["notes"])
    assert any("MOCK disclaimer" in note for note in confirm(dict(preview, disclaimer=None))["notes"])
