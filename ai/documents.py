"""A4 S3 — document ingest (pasted/exported text), same frozen shape as CSV.

Boundary, stated plainly: pulling text out of a PDF/DOCX *binary* needs a parser
dependency, and new libraries need an A0 sign. This module therefore starts from
text that has already been lifted (paste, export, or a future signed parser) and
does the part that is A4's: recognise columns, repair only unambiguous OCR
digit/letter swaps, and flag placeholders and page furniture instead of turning
them into courses.

Conservative by design: a character is repaired only when it is flanked by digits
on both sides (`1O1` -> `101`). Anything merely suspicious (`CSE-1B`) is left
alone and flagged for a human, because a corrupted course code is worse than a
flagged one.
"""

from __future__ import annotations

import re

from ai.ingest import COLUMN_ALIASES, DURATION_ALIASES, ROW_FIELDS, _as_int, _flag, stamp_row

PAGE_RE = re.compile(r"^page\s+\d+\s+(?:of|/)\s*\d+$", re.IGNORECASE)
CELL_SPLIT_RE = re.compile(r"\s{2,}|\t+")
CONFUSABLE = {"O": "0", "o": "0", "I": "1", "l": "1", "S": "5", "B": "8"}
PLACEHOLDERS = {"(vacant)", "vacant", "tbd", "tba", "-", "--", "n/a", "na", "?", "none"}


def is_digits_with_lookalikes(token: str) -> bool:
    """True for codes like `10l` — digits plus lookalike letters, nothing else.

    `CS101` and `CSE-1B` are legitimate codes and must never be called suspicious,
    or reviewers learn to ignore the flags entirely.
    """
    return any(char.isdigit() for char in token) and all(char.isdigit() or char in CONFUSABLE for char in token)


def repair_ocr(token: str) -> tuple:
    """(repaired_token, repairs, suspects) — both-neighbours-digits repairs only."""
    chars = list(token)
    repairs: list = []
    suspects: list = []
    for index, char in enumerate(chars):
        if char not in CONFUSABLE:
            continue
        left = chars[index - 1] if index else ""
        right = chars[index + 1] if index + 1 < len(chars) else ""
        if left.isdigit() and right.isdigit():
            repairs.append(f"{char}->{CONFUSABLE[char]} at {index}")
            chars[index] = CONFUSABLE[char]
    if not repairs and is_digits_with_lookalikes(token):
        suspects.append(f"{token!r} is digits plus lookalike letters; needs a human")
    return "".join(chars), repairs, suspects


def _cell(value: str):
    text = (value or "").strip()
    if text.lower() in PLACEHOLDERS:
        return None, True
    return (text or None), False


def cells_of(line: str) -> list:
    return [cell for cell in CELL_SPLIT_RE.split(line.strip()) if cell.strip()]


def header_map(cells: list, flags: list, line: int) -> dict:
    mapping: dict = {}
    for index, cell in enumerate(cells):
        key = COLUMN_ALIASES.get(cell.strip().lower())
        if key is not None:
            mapping[key] = index
    if not any(key in mapping for key in ("course", "section")):
        flags.append(_flag("missing_column", line, "no course/section column in the document header"))
    return mapping


def looks_like_header(cells: list) -> bool:
    mapped = {COLUMN_ALIASES.get(cell.strip().lower()) for cell in cells}
    return "course" in mapped and "section" in mapped


def extract_document(text: str) -> dict:
    flags: list = []
    rows: list = []
    mapping: dict = {}
    header_seen = False
    header_line = None
    data_rows = 0
    clean_rows = 0
    flagged_rows = 0

    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line:
            continue
        if PAGE_RE.match(line):
            flags.append(_flag("page_marker", number, "page furniture skipped"))
            continue
        cells = cells_of(line)
        if looks_like_header(cells):
            mapping = header_map(cells, flags, number)
            header_seen = True
            header_line = number
            continue
        if not header_seen or len(cells) < 2:
            flags.append(_flag("ignored_line", number, f"not a timetable row: {line[:40]!r}"))
            continue

        data_rows += 1
        row_index = len(rows)  # index in the returned rows, not the raw counter
        before = len(flags)
        row = {field: None for field in ROW_FIELDS}
        for field, index in mapping.items():
            raw_cell = cells[index] if index < len(cells) else ""
            value, was_placeholder = _cell(raw_cell)
            if was_placeholder:
                flags.append(_flag("vacancy_placeholder", number, f"{field} placeholder {raw_cell!r} needs manual entry"))
            if field == "course" and value:
                value, repairs, suspects = repair_ocr(value)
                if repairs:
                    flags.append(_flag("ocr_digit", number, f"repaired {raw_cell!r} -> {value!r} ({'; '.join(repairs)})"))
                for suspect in suspects:
                    flags.append(_flag("ocr_suspect", number, f"{raw_cell!r}: {suspect}"))
            row[field] = value
        if len(cells) != len(mapping):
            flags.append(_flag("row_cell_count", number, f"{len(cells)} cells for {len(mapping)} known columns"))

        row["strength"] = _as_int(row["strength"])
        duration_key = str(row["duration_min"]).strip().lower() if row["duration_min"] else ""
        row["duration_min"] = DURATION_ALIASES.get(duration_key, _as_int(row["duration_min"]))
        if not row["teacher"] and not any(flag["code"] == "vacancy_placeholder" and flag["line"] == number for flag in flags):
            flags.append(_flag("missing_teacher", number, "no teacher named; needs manual entry"))
        if row["strength"] is None:
            flags.append(_flag("missing_strength", number, "group size missing; capacity cannot be checked"))
        stamp_row(flags, before, row_index)
        if len(flags) == before:
            clean_rows += 1
        else:
            flagged_rows += 1
        rows.append(row)

    if not header_seen:
        return {"rows": [], "confidence": 0.0, "flags": flags + [_flag("no_header", None, "no column header found")]}
    # Schema gap, reported once: every row is untyped, but that is not a row-parsing
    # failure, so it must not drag `confidence` (which measures row parsing) down.
    if "room_type" not in mapping:
        flags.append(_flag("missing_room_type", header_line, "document has no room type column; every row is untyped"))
    confidence = round(clean_rows / data_rows, 2) if data_rows else 0.0
    if flagged_rows:
        flags.append(_flag("needs_review", None, f"{flagged_rows} row(s) need a human before import"))
    return {"rows": rows, "confidence": confidence, "flags": flags}
