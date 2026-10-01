"""A4 S2 verify — CSV extract reproduces the S1 goldens exactly."""

from __future__ import annotations

from ai import fixtures
from ai.ingest import extract, extract_csv


def codes(result) -> set:
    return {flag["code"] for flag in result["flags"]}


def test_clean_export_matches_the_golden_rows_and_has_no_flags():
    result = extract_csv(fixtures.text_of("csv-basic"))
    assert result["rows"] == fixtures.golden_of("csv-basic")["rows"]
    assert result["flags"] == [] and result["confidence"] == 1.0


def test_messy_export_reproduces_the_golden_including_the_duplicate_drop():
    golden = fixtures.golden_of("csv-messy")
    result = extract_csv(fixtures.text_of("csv-messy"))
    assert result["rows"] == golden["rows"]
    assert len(result["rows"]) == 4, "duplicate must be dropped, not doubled"
    assert set(golden["flag_codes"]) <= codes(result)
    assert result["confidence"] == 0.4  # 2 clean rows out of 5


def test_confidence_is_a_count_not_a_vibe():
    result = extract_csv(fixtures.text_of("csv-basic"))
    assert result["confidence"] == round(4 / 4, 2)
    assert 0.0 <= extract_csv(fixtures.text_of("csv-messy"))["confidence"] <= 1.0


def test_quoted_fields_with_commas_survive():
    text = 'course,section,teacher,strength,duration,room_type,dept\n"CS301, Advanced II",CSE-B,t-x,60,90,theory,CSE\n'
    result = extract_csv(text)
    assert result["rows"][0]["course"] == "CS301, Advanced II"
    assert result["flags"] == []


def test_column_aliases_and_hr_style_durations_are_understood():
    text = "subject,class,faculty,students,duration\nCS501,CSE-C,t-y,55,3hr\n"
    row = extract_csv(text)["rows"][0]
    assert (row["course"], row["section"], row["teacher"], row["strength"], row["duration_min"]) == ("CS501", "CSE-C", "t-y", 55, 180)


def test_a_missing_required_column_yields_no_rows_and_a_flag():
    result = extract_csv("course,teacher\nCS101,t-rao\n")
    assert result["rows"] == [] and "missing_column" in codes(result)


def test_unknown_sources_and_empty_input_are_flagged_not_guessed():
    assert extract("anything", source="xls")["flags"][0]["code"] == "unsupported_source"
    assert extract_csv("   \n\n")["flags"][0]["code"] == "empty_document"


def test_extraction_is_deterministic():
    for name in fixtures.names():
        if fixtures.load(name)["source"] == "csv":
            assert extract_csv(fixtures.text_of(name)) == extract_csv(fixtures.text_of(name)), name
