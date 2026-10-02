"""A4 S2 — CSV ingest. Deterministic, no LLM anywhere in this path.

Frozen contract: `Ingest.extract(file) -> {rows[], confidence, flags[]}`.

The extractor never guesses and never silently drops a row: anything it cannot
read becomes a flag, and `confidence` is the share of data rows that came through
with no flag at all — a count, not a vibe. A wrong-but-confident ingest is worse
than a flagged one, because the teacher only sees the preview.

`.xlsx` rides this exact path: first sheet only → plain-text grid → `extract_csv`,
so mapping, validation, confidence and flags are shared by construction, not by twin code.
Multi-sheet workbooks are a stated v2 non-goal: sheets after the first are ignored.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path

from openpyxl import load_workbook

REQUIRED_COLUMNS = ("course", "section")
MIN_DURATION_MIN = 60
MAX_DURATION_MIN = 180
ROOM_TYPES = ("theory", "lab")
# Hard reject: absurd files never reach the preview. S9's 500-row cap still
# truncates normal payloads downstream; this one refuses instead of parsing.
MAX_INGEST_ROWS = 10_000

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
    if len(reader) - 1 > MAX_INGEST_ROWS:
        return {
            "rows": [],
            "confidence": 0.0,
            "flags": flags + [_flag("too_many_rows", None, f"{len(reader) - 1} data rows exceed the {MAX_INGEST_ROWS} limit; split the upload")],
        }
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


def _xlsx_cell(value) -> str:
    """One Excel cell as stripped text. Integral floats collapse so 100.0 reads as 100."""
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def extract_xlsx(path) -> dict:
    """First worksheet only → text grid → `extract_csv`. Blank rows never become rows."""
    sheet = load_workbook(path, read_only=True, data_only=True).worksheets[0]
    buf = io.StringIO()
    writer = csv.writer(buf)
    usable = False
    for excel_row in sheet.iter_rows(values_only=True):
        cells = [_xlsx_cell(value) for value in excel_row]
        if not any(cells):
            continue
        usable = True
        writer.writerow(cells)
    if not usable:
        return {"rows": [], "confidence": 0.0, "flags": [_flag("empty_document", None, "no usable lines")]}
    return extract_csv(buf.getvalue())


def extract_file(path) -> dict:
    """Extension-dispatched file entry: .csv → existing path, .xlsx → first-sheet path."""
    suffix = Path(path).suffix.lower()
    if suffix == ".csv":
        return extract_csv(Path(path).read_text(encoding="utf-8-sig"))
    if suffix == ".xlsx":
        return extract_xlsx(path)
    raise ValueError(f"unsupported extension {suffix or str(path)!r}: expected .csv or .xlsx")
