"""A4 P56 verify — .xlsx ingest reproduces the CSV goldens through the same core.

No binary fixtures: every workbook is built in-test with openpyxl into tmp_path.
"""

from __future__ import annotations

import pytest
from openpyxl import Workbook

from ai import fixtures
from ai.ingest import extract_csv, extract_file, extract_xlsx


def write_xlsx(path, grid, second_sheet=None):
    """CSV fixture text → workbook grid; comment lines become single-cell rows."""
    book = Workbook()
    sheet = book.active
    sheet.title = "Timetable"
    for row in grid:
        sheet.append(row)
    if second_sheet is not None:
        other = book.create_sheet("Second")
        for row in second_sheet:
            other.append(row)
    book.save(path)
    return path


def grid_of(name):
    return [line.split(",") if not line.startswith("#") else [line] for line in fixtures.text_of(name).splitlines() if line.strip()]


def codes(result) -> set:
    return {flag["code"] for flag in result["flags"]}


def test_happy_path_matches_the_csv_golden_and_ignores_later_sheets(tmp_path):
    path = write_xlsx(tmp_path / "basic.xlsx", grid_of("csv-basic"), second_sheet=[["junk", "rows", "here"], ["CS999", "X", "t-x"]])
    result = extract_xlsx(path)
    assert result == extract_csv(fixtures.text_of("csv-basic")), "same core must give byte-identical output"
    assert result["rows"] == fixtures.golden_of("csv-basic")["rows"]
    assert result["flags"] == [] and result["confidence"] == 1.0


def test_messy_sheet_flags_bad_rows_exactly_like_csv(tmp_path):
    path = write_xlsx(tmp_path / "messy.xlsx", grid_of("csv-messy"))
    result = extract_xlsx(path)
    assert result == extract_csv(fixtures.text_of("csv-messy"))
    assert len(result["rows"]) == 4, "duplicate must be dropped, not doubled"
    assert set(fixtures.golden_of("csv-messy")["flag_codes"]) <= codes(result)
    assert result["confidence"] == 0.4


def test_missing_header_column_yields_no_rows_and_a_flag(tmp_path):
    path = write_xlsx(tmp_path / "noheader.xlsx", [["course", "teacher"], ["CS101", "t-rao"]])
    result = extract_xlsx(path)
    assert result["rows"] == [] and "missing_column" in codes(result)


def test_empty_sheet_is_flagged_not_guessed(tmp_path):
    assert extract_xlsx(write_xlsx(tmp_path / "empty.xlsx", []))["flags"][0]["code"] == "empty_document"
    assert extract_xlsx(write_xlsx(tmp_path / "blanks.xlsx", [["", ""], [None, "  "]]))["flags"][0]["code"] == "empty_document"


def test_extension_dispatch_csv_ok_and_unknown_clean_valueerror(tmp_path):
    csv_path = tmp_path / "basic.csv"
    csv_path.write_text(fixtures.text_of("csv-basic"), encoding="utf-8")
    assert extract_file(csv_path) == extract_csv(fixtures.text_of("csv-basic"))
    assert extract_file(write_xlsx(tmp_path / "basic.xlsx", grid_of("csv-basic")))["confidence"] == 1.0
    with pytest.raises(ValueError, match="unsupported extension"):
        extract_file(tmp_path / "notes.txt")
