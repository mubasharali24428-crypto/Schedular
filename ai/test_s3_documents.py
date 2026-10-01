"""A4 S3 verify — document text extract: page furniture, OCR, placeholders."""

from __future__ import annotations

from ai import fixtures
from ai.documents import extract_document, repair_ocr
from ai.ingest import extract


def codes(result) -> set:
    return {flag["code"] for flag in result["flags"]}


def test_pasted_document_matches_the_golden_rows():
    golden = fixtures.golden_of("doc-pasted")
    result = extract_document(fixtures.text_of("doc-pasted"))
    assert result["rows"] == golden["rows"]
    assert set(golden["flag_codes"]) <= codes(result)


def test_page_furniture_and_headings_never_become_rows():
    result = extract_document(fixtures.text_of("doc-pasted"))
    courses = [row["course"] for row in result["rows"]]
    assert courses == ["CS101", "PHY101 Lab", "ME110", "ECE201"]
    assert "page_marker" in codes(result) and "ignored_line" in codes(result)


def test_ocr_is_repaired_only_when_unambiguous():
    assert repair_ocr("PHY1O1")[:2] == ("PHY101", ["O->0 at 4"])


def test_legitimate_course_codes_are_never_called_suspicious():
    """Regression: the first rule flagged CS101 itself, which trains people to
    ignore flags. Only digits-plus-lookalikes may be questioned."""
    for legit in ("CS101", "CSE-1B", "ECE201", "PHY101 Lab"):
        repaired, fixes, suspects = repair_ocr(legit)
        assert (repaired, fixes, suspects) == (legit, [], []), legit


def test_ambiguous_ocr_is_flagged_for_a_human():
    text = "Course   Section   Teacher   Strength   Duration\n10l   CSE-C     t-z       40         90\n"
    result = extract_document(text)
    assert result["rows"][0]["course"] == "10l", "ambiguous text must not be rewritten"
    assert "ocr_suspect" in codes(result)


def test_a_vacancy_placeholder_is_missing_not_a_teacher_named_vacant():
    result = extract_document(fixtures.text_of("doc-pasted"))
    mech = next(row for row in result["rows"] if row["course"] == "ME110")
    assert mech["teacher"] is None and "vacancy_placeholder" in codes(result)


def test_document_without_a_header_is_refused_not_guessed():
    result = extract_document("some prose about timetables\nnothing tabular here\n")
    assert result["rows"] == [] and "no_header" in codes(result)


def test_dispatch_reaches_documents_and_confidence_is_row_level():
    result = extract(fixtures.text_of("doc-pasted"), source="pdf")
    assert result["rows"] == fixtures.golden_of("doc-pasted")["rows"]
    assert result["confidence"] == 0.5  # CS101 and ECE201 parsed clean, PHY101 + ME110 flagged
