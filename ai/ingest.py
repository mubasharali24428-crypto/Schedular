"""A4 S2 — CSV ingest. Deterministic, no LLM anywhere in this path.

Frozen contract: `Ingest.extract(file) -> {rows[], confidence, flags[]}`.

The extractor never guesses and never silently drops a row: anything it cannot
read becomes a flag, and `confidence` is the share of data rows that came through
with no flag at all — a count, not a vibe. A wrong-but-confident ingest is worse
than a flagged one, because the teacher only sees the preview.
"""

from __future__ import annotations

import csv
import io

REQUIRED_COLUMNS = ("course", "section")
MIN_DURATION_MIN = 60
MAX_DURATION_MIN = 180
ROOM_TYPES = ("theory", "lab")

COLUMN_ALIASES = {
    "course": "course",
    "subject": "course",
    "paper": "course",
    "section": "section",
    "class": "section",
    "batch": "section",
    "teacher": "teacher",
    "faculty": "teacher",
    "instructor": "teacher",
    "strength": "strength",
    "students": "strength",
    "count": "strength",
    "duration": "duration_min",
    "duration_min": "duration_min",
    "duration_minutes": "duration_min",
    "room_type": "room_type",
    "type": "room_type",
    "dept": "dept",
    "department": "dept",
}

DURATION_ALIASES = {
    "1": 60,
    "1hr": 60,
    "1 hour": 60,
    "1.5": 90,
    "1.5hr": 90,
    "2": 120,
    "2hr": 120,
    "3": 180,
    "3hr": 180,
}

ROW_FIELDS = ("course", "section", "teacher", "strength", "duration_min", "room_type", "dept")


def _flag(code: str, line: int | None, detail: str, row: int | None = None) -> dict:
    """A flag entry. `row` is the 0-based data-row index, or None for file-level flags.

    S4 added `row` so a preview can show a teacher which row each complaint is about;
    the frozen contract only says `flags[]`, so this is A4's own entry shape.
    """
    return {"code": code, "line": line, "row": row, "detail": detail}


def stamp_row(flags: list, start: int, row: int) -> None:
    """Attribute every flag appended since `start` to the data row being parsed."""
    for flag in flags[start:]:
        if flag["row"] is None:
            flag["row"] = row


def _clean(value: str):
    value = value.strip()
    return value or None


def _as_int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _duration(value):
    """Minutes as an int, accepting '3hr' / '1.5' style cells."""
    if value is None:
        return None
    key = str(value).strip().lower()
    if key in DURATION_ALIASES:
        return DURATION_ALIASES[key]
    return _as_int(key)


def read_lines(text: str) -> tuple:
    """(data lines, pre-parse flags) — comments and blanks never become rows."""
    lines: list = []
    flags: list = []
    for number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            flags.append(_flag("comment_line", number, "skipped comment line"))
            continue
        lines.append(stripped)
    return lines, flags


def header_map(header_row: list, flags: list, line: int) -> dict:
    mapping: dict = {}
    for index, cell in enumerate(header_row):
        key = COLUMN_ALIASES.get((cell or "").strip().lower())
        if key is None:
            if (cell or "").strip():
                flags.append(_flag("unknown_column", line, f"column {cell!r} ignored"))
            continue
        mapping[key] = index
    for required in REQUIRED_COLUMNS:
        if required not in mapping:
            flags.append(_flag("missing_column", line, f"required column {required!r} absent"))
    return mapping


def extract_csv(text: str) -> dict:
    lines, flags = read_lines(text)
    if not lines:
        return {"rows": [], "confidence": 0.0, "flags": [_flag("empty_document", None, "no usable lines")]}

    reader = list(csv.reader(io.StringIO("\n".join(lines))))
    header_line = 1
    mapping = header_map(reader[0], flags, header_line)
    if any(flag["code"] == "missing_column" for flag in flags):
        return {"rows": [], "confidence": 0.0, "flags": flags}

    rows: list = []
    seen: set = set()
    data_rows = 0
    clean_rows = 0
    row_flags = 0
    for offset, cells in enumerate(reader[1:], start=2):
        if not any(cell.strip() for cell in cells):
            continue
        data_rows += 1
        # Index into the rows we actually return: a dropped duplicate must not shift
        # every later row's flags onto the wrong record (S4 caught this).
        row_index = len(rows)
        before = len(flags)

        def cell(field):
            index = mapping.get(field)
            return _clean(cells[index]) if index is not None and index < len(cells) else None

        row = {
            "course": cell("course"),
            "section": cell("section"),
            "teacher": cell("teacher"),
            "strength": _as_int(cell("strength")),
            "duration_min": _duration(cell("duration_min")),
            "room_type": cell("room_type"),
            "dept": cell("dept"),
        }
        roll_call = tuple(row[field] for field in ROW_FIELDS)
        if roll_call in seen:
            # Unattributed on purpose: the duplicate is dropped, so there is no row
            # left in the preview for a teacher to act on.
            flags.append(_flag("duplicate_row", offset, f"duplicate of {row['course']} {row['section']}"))
            row_flags += 1
            continue
        seen.add(roll_call)

        if not row["teacher"]:
            flags.append(_flag("missing_teacher", offset, "no teacher named; needs manual entry"))
        if row["strength"] is None:
            flags.append(_flag("missing_strength", offset, "group size missing; capacity cannot be checked"))
        if row["duration_min"] is None or not MIN_DURATION_MIN <= row["duration_min"] <= MAX_DURATION_MIN:
            flags.append(
                _flag("duration_out_of_range", offset, f"duration {row['duration_min']} outside {MIN_DURATION_MIN}-{MAX_DURATION_MIN}")
            )
        if row["room_type"] is not None and row["room_type"].lower() not in ROOM_TYPES:
            flags.append(_flag("unknown_room_type", offset, f"room type {row['room_type']!r} not theory/lab"))
            row["room_type"] = None
        if row["room_type"]:
            row["room_type"] = row["room_type"].lower()
        stamp_row(flags, before, row_index)
        if len(flags) == before:
            clean_rows += 1
        else:
            row_flags += 1
        rows.append(row)

    confidence = round(clean_rows / data_rows, 2) if data_rows else 0.0
    if row_flags:
        flags.append(_flag("needs_review", None, f"{row_flags} row(s) need a human before import"))
    return {"rows": rows, "confidence": confidence, "flags": flags}


def extract(text: str, source: str = "csv") -> dict:
    """Entry point mirroring the frozen `Ingest.extract` contract."""
    if source in ("csv", "text/csv"):
        return extract_csv(text)
    if source in ("document", "pdf", "docx"):
        from ai.documents import extract_document  # S3; import kept inside its branch

        return extract_document(text)
    return {"rows": [], "confidence": 0.0, "flags": [_flag("unsupported_source", None, f"cannot read {source!r}")]}
