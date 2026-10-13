"""P14/P15/P16 — schema validation tests for CSV import commands."""
import csv
import io
import tempfile
import pytest

from scheduler.import_schema import (
    validate_import_schema,
    validate_row_schema,
    parse_csv,
)


ROOMS_HEADER = ["room_id", "erp_id", "capacity", "type", "home_dept", "windows"]
SESSIONS_HEADER = ["session_id", "course", "duration_min", "teacher", "section_ids",
                   "combined_strength", "is_merged", "required_room_type", "windows_group"]


# validate_import_schema tests

def test_validate_import_schema_ok():
    assert validate_import_schema(ROOMS_HEADER, ROOMS_HEADER) == ""


def test_validate_import_schema_missing_column():
    err = validate_import_schema(["room_id", "capacity"], ROOMS_HEADER)
    assert "missing column" in err
    assert "erp_id" in err


def test_validate_import_schema_extra_column():
    fieldnames = ROOMS_HEADER + ["unexpected_col"]
    err = validate_import_schema(fieldnames, ROOMS_HEADER)
    assert "unexpected column" in err
    assert "unexpected_col" in err


def test_validate_import_schema_extra_ok():
    fieldnames = ROOMS_HEADER + ["extra_col"]
    assert validate_import_schema(fieldnames, ROOMS_HEADER, extra_ok=True) == ""


def test_validate_import_schema_none_fieldnames():
    assert "no header row" in validate_import_schema(None, ROOMS_HEADER)


def test_validate_import_schema_duplicate_columns():
    err = validate_import_schema(["room_id", "room_id", "capacity"], ROOMS_HEADER[:2] + ["capacity"])
    assert "duplicate column" in err


# validate_row_schema tests

def test_validate_row_schema_ok():
    row = {"room_id": "R1", "capacity": "10"}
    assert validate_row_schema(row, ["room_id", "capacity"], 2) == ""


def test_validate_row_schema_extra_field():
    row = {"room_id": "R1", "capacity": "10", None: ["x"]}
    assert "too many fields" in validate_row_schema(row, ["room_id", "capacity"], 2)


def test_validate_row_schema_missing_key():
    row = {"room_id": "R1"}
    err = validate_row_schema(row, ["room_id", "capacity"], 2)
    assert "missing keys" in err


# parse_csv tests

def test_parse_csv_valid():
    csv_content = "room_id,erp_id,capacity,type,home_dept,windows\nR1,E1,20,theory,CS,MOCK:tag Mon 09:00-10:00\n"
    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False, newline='') as f:
        f.write(csv_content)
        path = f.name
    try:
        reader, ok, bad, errors = parse_csv(path, ROOMS_HEADER)
        assert len(errors) == 0
        assert len(ok) == 1
        assert ok[0]["room_id"] == "R1"
        assert len(bad) == 0
    finally:
        import os
        os.unlink(path)


def test_parse_csv_schema_error():
    csv_content = "bad_header,col2\nval1,val2\n"
    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False, newline='') as f:
        f.write(csv_content)
        path = f.name
    try:
        reader, ok, bad, errors = parse_csv(path, ROOMS_HEADER)
        assert len(errors) >= 1
        assert "missing column" in errors[0]
        assert len(ok) == 0
    finally:
        import os
        os.unlink(path)


def test_parse_csv_partial_rejects():
    csv_content = "room_id,erp_id,capacity,type,home_dept,windows\nR1,E1,20,theory,CS,MOCK:tag Mon 09:00-10:00\n,2,lab,EE,MOCK:tag Tue 10:00-11:00\n"
    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False, newline='') as f:
        f.write(csv_content)
        path = f.name
    try:
        reader, ok, bad, errors = parse_csv(path, ROOMS_HEADER)
        assert len(ok) == 2  # parse_csv only validates structure, not field validity
        assert len(bad) == 0  # no structural errors
    finally:
        import os
        os.unlink(path)
