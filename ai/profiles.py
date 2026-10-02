"""A4 P57 — ERP dump ingest profiles: named header→canonical maps.
Different ERP exports rename columns ("Course Code" vs "course"); in-memory only, no DB.
Reuse note: extract_csv's row builder is inline + header_map hardcodes COLUMN_ALIASES,
so this module rewrites the header row to canonical names, then the untouched core
owns rows/flags/confidence (ingest.py not refactored — out of lane scope).
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from openpyxl import load_workbook

from ai.ingest import COLUMN_ALIASES, extract_csv

# Starter set: 10 ERP-ish spellings; the rest of erp_generic is the COLUMN_ALIASES base below.
ERP_GENERIC_EXTRA = {
    "course code": "course",
    "course_code": "course",
    "division": "section",
    "lecturer": "teacher",
    "faculty name": "teacher",
    "headcount": "strength",
    "enrollment": "strength",
    "duration hrs": "duration_min",
    "duration_hours": "duration_min",
    "venue": "room_type",
}

PROFILES = {"default": dict(COLUMN_ALIASES), "erp_generic": {**COLUMN_ALIASES, **ERP_GENERIC_EXTRA}}


def resolve(profile_name: str, header_cell) -> str | None:
    """Canonical field, or None for unknown/blank headers (never raises). Unknown profile → ValueError."""
    if profile_name not in PROFILES:
        raise ValueError(f"unknown ingest profile {profile_name!r}: expected one of {sorted(PROFILES)}")
    key = str(header_cell or "").strip().lower()
    return PROFILES[profile_name].get(key) if key else None


def _cell(value) -> str:
    """Twin of ingest._xlsx_cell (100.0 → "100"); kept local, ingest.py untouched."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _grid_to_text(grid) -> str:
    buf = io.StringIO()
    csv.writer(buf).writerows([[_cell(value) for value in row] for row in grid])
    return buf.getvalue()


def _canonicalize_header(text: str, mapping: dict) -> str:
    """First non-comment line rewritten to canonical names; unknown kept verbatim so the core flags unknown_column."""
    lines = text.splitlines()
    for i, raw in enumerate(lines):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        cells = next(csv.reader([raw]))
        out = io.StringIO()
        csv.writer(out).writerow([mapping.get((cell or "").strip().lower(), cell) for cell in cells])
        lines[i] = out.getvalue().strip()
        break
    return "\n".join(lines)


def extract_with_profile(source, profile: str = "default") -> dict:
    """Ingest.extract contract via a named profile; source = CSV text | grid | .csv/.xlsx path (first sheet)."""
    mapping = PROFILES.get(profile)
    if mapping is None:
        raise ValueError(f"unknown ingest profile {profile!r}: expected one of {sorted(PROFILES)}")
    if isinstance(source, (list, tuple)):
        text = _grid_to_text(source)
    elif "\n" not in str(source) and Path(str(source)).is_file():
        path = Path(str(source))
        if path.suffix.lower() == ".xlsx":
            sheet = load_workbook(path, read_only=True, data_only=True).worksheets[0]
            text = _grid_to_text(list(sheet.iter_rows(values_only=True)))
        elif path.suffix.lower() == ".csv":
            text = path.read_text(encoding="utf-8-sig")
        else:
            raise ValueError(f"unsupported extension {path.suffix or str(path)!r}: expected .csv or .xlsx")
    elif "\n" not in str(source) and Path(str(source)).suffix.lower() in (".csv", ".xlsx"):
        raise ValueError(f"profile ingest path {str(source)!r} does not exist")
    else:
        text = source if isinstance(source, str) else str(source)
    return extract_csv(_canonicalize_header(text, mapping))
