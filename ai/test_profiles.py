"""A4 P57 verify — profiles compose over the untouched CSV/xlsx core."""

from __future__ import annotations

import pytest
from openpyxl import Workbook

from ai import fixtures
from ai.ingest import extract_csv, extract_xlsx
from ai.profiles import extract_with_profile, resolve

ERP_TEXT = (
    "Course Code,Division,Faculty Name,Headcount,Duration Hrs,Venue,Department\n"
    "CS101,CSE-A,t-rao,100,180,theory,CSE\n"
    "CS102 Lab,CSE-A,t-iyer,60,90,lab,CSE\n"
    "MA101,CSE-A,t-menon,120,90,theory,MATH\n"
    "ECE201,ECE-B,t-shah,80,120,theory,ECE\n"
)


def test_default_profile_is_byte_parity_with_the_core():
    for name in ("csv-basic", "csv-messy"):
        assert extract_with_profile(fixtures.text_of(name), "default") == extract_csv(fixtures.text_of(name))


def test_erp_generic_variants_yield_the_golden_rows():
    assert (resolve("erp_generic", "Course Code"), resolve("erp_generic", "HEADCOUNT")) == ("course", "strength")
    result = extract_with_profile(ERP_TEXT, "erp_generic")
    assert result["rows"] == fixtures.golden_of("csv-basic")["rows"]
    assert result["flags"] == [] and result["confidence"] == 1.0


def test_unknown_profile_raises_and_unknown_header_flags():
    with pytest.raises(ValueError, match="unknown ingest profile"):
        resolve("sap_v9", "course")
    with pytest.raises(ValueError, match="unknown ingest profile"):
        extract_with_profile("course,section\nCS101,CSE-A", "sap_v9")
    assert resolve("default", "mystery_col") is None and resolve("default", None) is None
    result = extract_with_profile("course,section,mystery_col\nCS101,CSE-A,x\n", "default")
    assert len(result["rows"]) == 1 and "unknown_column" in {f["code"] for f in result["flags"]}


def write_xlsx(path, grid):  # twin of test_xlsx_ingest.write_xlsx; test modules stay uncoupled
    book = Workbook()
    sheet = book.active
    for row in grid:
        sheet.append(row)
    book.save(path)
    return path


def test_profile_path_composes_with_xlsx(tmp_path):
    plain = write_xlsx(tmp_path / "basic.xlsx", [line.split(",") for line in fixtures.text_of("csv-basic").splitlines()])
    assert extract_with_profile(plain, "default") == extract_xlsx(plain)
    erp = write_xlsx(tmp_path / "erp.xlsx", [line.split(",") for line in ERP_TEXT.splitlines()])
    assert extract_with_profile(erp, "erp_generic")["rows"] == fixtures.golden_of("csv-basic")["rows"]
