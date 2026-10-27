"""Turn an uploaded file of almost any *tabular* format into CSV bytes for the
existing import pipeline.

Locked-stack note: only stdlib + openpyxl (already a declared dependency) are
used. PDF / DOC / image extraction needs python-docx / pypdf / Pillow, which
are NOT in the locked stack, so those formats are refused with a clear message
rather than silently failing. Executables/scripts are always refused: an upload
is data, never something we run.

Everything here is pure (bytes in, bytes out) so it is unit-tested without a
request.
"""
from __future__ import annotations

import csv
import io
import json
import os

MAX_BYTES = 5 * 1024 * 1024  # 5 MB — a timetable import is never larger

# Never accept something we could be tempted to execute.
EXECUTABLE_EXTS = {
    ".exe", ".msi", ".com", ".scr", ".bat", ".cmd", ".ps1", ".vbs", ".js",
    ".jar", ".sh", ".bash", ".zsh", ".py", ".php", ".rb", ".pl", ".dll",
    ".so", ".dylib", ".app", ".apk", ".bin",
}
TEXT_TABLE_EXTS = {".csv", ".tsv", ".txt"}
JSON_EXTS = {".json"}
XLSX_EXTS = {".xlsx"}
# Accepted by the browser but not auto-parseable without parsers we do not ship.
NEEDS_PARSER_EXTS = {".pdf", ".doc", ".docx", ".rtf", ".odt", ".png", ".jpg",
                     ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}


class IngestError(Exception):
    """A readable reason the upload cannot be turned into import rows."""


def _ext(filename: str) -> str:
    return os.path.splitext(filename or "")[0:2][1].lower()


def _rows_to_csv(rows: list[list]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return buf.getvalue()


def _json_to_csv(text: str) -> str:
    data = json.loads(text)
    if isinstance(data, dict):
        data = data.get("rows") or data.get("data") or []
    if not isinstance(data, list) or not data:
        raise IngestError("JSON must be a non-empty list of objects.")
    if isinstance(data[0], dict):
        headers = list(data[0].keys())
        # keep a stable union in first-seen order
        for item in data:
            for key in item:
                if key not in headers:
                    headers.append(key)
        rows = [headers] + [[item.get(h, "") for h in headers] for item in data]
    else:  # list of lists
        rows = data
    return _rows_to_csv(rows)


def _text_table_to_csv(text: str) -> str:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
    except csv.Error:
        dialect = csv.excel  # comma default
    reader = csv.reader(io.StringIO(text), dialect)
    return _rows_to_csv([row for row in reader])


def _xlsx_to_csv(data: bytes) -> str:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        sheet = wb.active
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    finally:
        wb.close()
    if not rows:
        raise IngestError("The spreadsheet's first sheet is empty.")
    return _rows_to_csv(rows)


def to_csv_bytes(filename: str, data: bytes) -> bytes:
    """Return CSV bytes ready for services.validate_import(). Raises IngestError
    with a user-readable message on anything we cannot or should not ingest."""
    ext = _ext(filename)
    if ext in EXECUTABLE_EXTS:
        raise IngestError("Executable/script uploads are refused — upload data, not programs.")
    if len(data) > MAX_BYTES:
        raise IngestError(f"File too large ({len(data) // 1024} KB) — the limit is "
                          f"{MAX_BYTES // (1024 * 1024)} MB.")
    if not data:
        raise IngestError("The file is empty.")
    if ext == ".csv":
        return data                    # already CSV — never re-serialise it
    if ext in XLSX_EXTS:
        return _xlsx_to_csv(data).encode("utf-8")
    if ext in NEEDS_PARSER_EXTS:
        raise IngestError("PDF, Word and image files are received, but turning them into "
                          "timetable rows needs a document parser (python-docx / pypdf / "
                          "Pillow) that is not in the locked stack yet. Approve those "
                          "parsers, or upload CSV / TSV / JSON / XLSX.")
    text = data.decode("utf-8-sig", errors="replace")
    if ext in JSON_EXTS:
        try:
            return _json_to_csv(text).encode("utf-8")
        except json.JSONDecodeError as exc:
            raise IngestError(f"Invalid JSON: {exc.msg}.") from None
    # .csv / .tsv / .txt / unknown-but-textual: treat as a delimited table.
    return _text_table_to_csv(text).encode("utf-8")
