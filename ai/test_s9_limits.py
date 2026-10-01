"""A4 S9 verify — caps are flagged, and failure never looks like success."""

from __future__ import annotations

from ai import fixtures, limits
from ai.ingest import extract_csv


def codes(payload) -> set:
    return {flag["code"] for flag in payload["flags"]}


def test_oversized_input_is_truncated_and_says_so():
    guarded = limits.guard_input("x" * (limits.MAX_INPUT_CHARS + 10))
    assert len(guarded["text"]) == limits.MAX_INPUT_CHARS
    assert codes(guarded) == {"input_truncated"}


def test_normal_input_is_left_alone():
    guarded = limits.guard_input(fixtures.text_of("csv-basic"))
    assert guarded["flags"] == [] and guarded["text"] == fixtures.text_of("csv-basic")


def test_the_row_cap_keeps_the_first_rows_and_flags_the_rest():
    rows = [{"course": f"C{index}"} for index in range(limits.MAX_ROWS + 5)]
    kept, flags = limits.guard_rows(rows)
    assert len(kept) == limits.MAX_ROWS and kept[0] == {"course": "C0"}
    assert flags[0]["code"] == "row_limit_exceeded" and str(limits.MAX_ROWS) in flags[0]["detail"]


def test_the_guarded_entry_point_still_matches_the_plain_extractor():
    guarded = limits.extract_guarded(fixtures.text_of("csv-basic"))
    assert guarded["rows"] == extract_csv(fixtures.text_of("csv-basic"))["rows"]
    assert guarded["flags"] == []


def test_an_unavailable_model_returns_a_fallback_that_claims_nothing():
    payload = limits.with_fallback(lambda: {"none": True}, model_available=False)
    assert payload["ok"] is False
    assert "not available" in payload["reason"]
    assert "Nothing has been imported" in payload["text"]
    assert "rows" not in payload and "assignments" not in payload, "a fallback must not invent a timetable"
    assert payload["actions"] and payload["disclaimer"]


def test_retries_are_bounded_and_then_it_gives_up():
    calls = []

    def exploding():
        calls.append(1)
        raise TimeoutError("model gateway timeout")

    payload = limits.with_fallback(exploding, attempts=3)
    assert len(calls) == 3, "must not retry forever"
    assert payload["ok"] is False and "TimeoutError" in payload["reason"]


def test_a_working_call_passes_through_untouched():
    assert limits.with_fallback(lambda value: {"value": value}, 7) == {"value": 7}


def test_fallbacks_are_deterministic():
    assert limits.fallback("offline", "paste") == limits.fallback("offline", "paste")
