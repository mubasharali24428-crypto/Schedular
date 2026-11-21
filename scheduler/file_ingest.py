"""Turn an uploaded file of almost any *tabular* format into CSV bytes for the
existing import pipeline.

Only declared dependencies are used: stdlib + openpyxl (spreadsheets),
python-docx (Word), pypdf (PDF). Image OCR needs the `tesseract` binary, which
is not shipped, so images are validated then reported as needing OCR — never
silently swallowed. Executables/scripts are always refused: an upload is data,
never something we run.

Everything here is pure (bytes in, bytes out) so it is unit-tested without a
request.
"""
from __future__ import annotations

import csv
import io
import json
import os
import re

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
DOCX_EXTS = {".docx"}
PDF_EXTS = {".pdf"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp", ".tif", ".tiff"}
# Legacy/other documents we cannot parse without yet more libraries.
LEGACY_DOC_EXTS = {".doc", ".rtf", ".odt", ".pages", ".wps"}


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
        for item in data:
            for key in item:
                if key not in headers:
                    headers.append(key)
        rows = [headers] + [[item.get(h, "") for h in headers] for item in data]
    else:
        rows = data
    return _rows_to_csv(rows)


def _text_table_to_csv(text: str) -> str:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;|")
    except csv.Error:
        dialect = csv.excel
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


def _docx_to_csv(data: bytes) -> str:
    """Word: use the first table if there is one (timetables usually arrive as
    tables), otherwise fall back to the paragraph lines."""
    from docx import Document
    doc = Document(io.BytesIO(data))
    for table in doc.tables:
        rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
        if len(rows) >= 1:
            return _rows_to_csv(rows)
    text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
    if not text.strip():
        raise IngestError("The Word document has no extractable table or text.")
    return _pdf_text_to_csv(text)


def _pdf_text_to_csv(text: str) -> str:
    """PDFs extract as loose lines. Split each line on tabs, then 2+ spaces,
    then commas — the most common tabular layouts in exported plans."""
    rows = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if "\t" in line:
            cells = line.split("\t")
        elif re.search(r"\s{2,}", line):
            cells = re.split(r"\s{2,}", line)
        else:
            cells = next(csv.reader([line]))
        rows.append([c.strip() for c in cells])
    if not rows:
        raise IngestError("The document has no extractable tabular text.")
    return _rows_to_csv(rows)


def _pdf_to_csv(data: bytes) -> str:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:
        raise IngestError("The PDF could not be read (damaged or not a real PDF).") from None
    if not text.strip():
        raise IngestError("The PDF has no extractable text — it may be a scanned image.")
    return _pdf_text_to_csv(text)


def _image_needs_ocr(data: bytes) -> str:
    """Validate it really is an image, then say precisely what is missing."""
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.verify()
    except Exception:
        raise IngestError("That file is not a readable image.") from None
    raise IngestError("Image received, but reading text from an image needs OCR "
                      "(the tesseract binary), which is not enabled. Upload CSV / "
                      "TSV / JSON / XLSX, or export the table as a PDF/Word file.")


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
    if ext in DOCX_EXTS:
        return _docx_to_csv(data).encode("utf-8")
    if ext in PDF_EXTS:
        return _pdf_to_csv(data).encode("utf-8")
    if ext in IMAGE_EXTS:
        return _image_needs_ocr(data).encode("utf-8")  # always raises (no OCR)
    if ext in LEGACY_DOC_EXTS:
        raise IngestError(f"{ext} files are accepted but not auto-parsed. Save as "
                          "DOCX / PDF / XLSX / CSV and upload again.")
    text = data.decode("utf-8-sig", errors="replace")
    if ext in JSON_EXTS:
        try:
            return _json_to_csv(text).encode("utf-8")
        except json.JSONDecodeError as exc:
            raise IngestError(f"Invalid JSON: {exc.msg}.") from None
    return _text_table_to_csv(text).encode("utf-8")
