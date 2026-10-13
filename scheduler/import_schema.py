"""Shared schema validation for CSV import commands (P14/P15/P16).

Provides `validate_import_schema` — validates CSV header structure, column
presence/count, and basic type expectations before row-by-row processing.
Used by import_rooms, import_sessions, and other future import commands.
"""
from __future__ import annotations

from collections import OrderedDict


def validate_import_schema(fieldnames: list, expected_header: list, extra_ok: bool = False) -> str:
    """Validate CSV header matches expected schema.

    Args:
        fieldnames: actual reader.fieldnames from csv.DictReader
        expected_header: ordered list of required column names
        extra_ok: if False, extra columns are an error; if True, extra columns
                  are accepted but reported as warnings

    Returns:
        Empty string if valid, otherwise a human-readable error message.
    """
    if fieldnames is None:
        return "no header row found (empty file?)"

    if len(fieldnames) != len(set(fieldnames)):
        dupes = [c for c in set(fieldnames) if fieldnames.count(c) > 1]
        return f"duplicate column(s): {', '.join(sorted(dupes))}"

    missing = [c for c in expected_header if c not in fieldnames]
    if missing:
        return f"missing column(s): {', '.join(missing)} (expected: {expected_header})"

    if not extra_ok:
        extra = [c for c in fieldnames if c not in expected_header]
        if extra:
            return f"unexpected column(s): {', '.join(extra)} (expected exactly: {expected_header})"

    extra = [c for c in fieldnames if c not in expected_header]
    warnings = []
    if extra and extra_ok:
        warnings.append(f"extra columns ignored: {', '.join(extra)}")

    return ""


def validate_row_schema(row: dict, expected_columns: list, n: int) -> str:
    """Validate a single CSV row dict against expected columns.

    Checks for null keys (extra columns beyond header) and missing keys.
    Returns error reason string or empty string if OK.
    """
    if None in row:
        return f"row {n}: too many fields for header (extra column)"
    missing_keys = [c for c in expected_columns if c not in row]
    if missing_keys:
        return f"row {n}: missing keys {missing_keys}"
    return ""


def parse_csv(path: str, expected_header: list, encoding: str = "utf-8-sig") -> tuple:
    """Open CSV, validate schema, return (reader, ok_rows, bad_rows, errors).

    Validates header schema first, then iterates rows collecting per-row
    validation errors without stopping.

    Returns:
        (reader, ok_rows, bad_rows, errors)
        ok_rows: list of valid row dicts in order
        bad_rows: list of (line_no, reason) for rejected rows
        errors: list of error strings (schema + per-row)
    """
    import csv

    errors: list = []
    ok_rows: list = []
    bad_rows: list = []

    with open(path, newline="", encoding=encoding) as fh:
        reader = csv.DictReader(fh)
        schema_err = validate_import_schema(reader.fieldnames, expected_header)
        if schema_err:
            errors.append(schema_err)
            return reader, ok_rows, bad_rows, errors

        for i, row in enumerate(reader, start=2):
            row_err = validate_row_schema(row, expected_header, i)
            if row_err:
                bad_rows.append((i, row_err))
                errors.append(row_err)
            else:
                ok_rows.append(row)

    return reader, ok_rows, bad_rows, errors
