"""scheduler.file_ingest: any tabular upload -> CSV bytes for the import pipeline."""
from __future__ import annotations

import io

import pytest

from scheduler import file_ingest


def test_csv_passes_through():
    data = b"a,b\n1,2\n"
    assert file_ingest.to_csv_bytes("x.csv", data) == data


def test_tsv_is_converted_to_csv():
    out = file_ingest.to_csv_bytes("x.tsv", b"a\tb\n1\t2\n").decode()
    assert out.splitlines()[0] == "a,b"
    assert out.splitlines()[1] == "1,2"


def test_json_array_of_objects_becomes_csv():
    out = file_ingest.to_csv_bytes(
        "x.json", b'[{"a": 1, "b": 2}, {"a": 3, "c": 4}]').decode()
    assert out.splitlines()[0] == "a,b,c"
    assert out.splitlines()[2] == "3,,4"


def test_invalid_json_is_a_readable_error():
    with pytest.raises(file_ingest.IngestError, match="Invalid JSON"):
        file_ingest.to_csv_bytes("x.json", b"{not json")


def test_xlsx_first_sheet_becomes_csv():
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.append(["room_id", "capacity"])
    ws.append(["R1", 40])
    buf = io.BytesIO()
    wb.save(buf)
    out = file_ingest.to_csv_bytes("rooms.xlsx", buf.getvalue()).decode()
    assert out.splitlines() == ["room_id,capacity", "R1,40"]


def test_executables_are_refused():
    with pytest.raises(file_ingest.IngestError, match="Executable"):
        file_ingest.to_csv_bytes("setup.exe", b"MZ...")
    with pytest.raises(file_ingest.IngestError, match="Executable"):
        file_ingest.to_csv_bytes("run.sh", b"#!/bin/sh")


def test_docx_table_becomes_csv():
    from docx import Document
    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "room_id"
    table.cell(0, 1).text = "capacity"
    table.cell(1, 0).text = "R1"
    table.cell(1, 1).text = "40"
    buf = io.BytesIO()
    doc.save(buf)
    out = file_ingest.to_csv_bytes("rooms.docx", buf.getvalue()).decode()
    assert out.splitlines() == ["room_id,capacity", "R1,40"]


def test_pdf_text_lines_become_csv():
    out = file_ingest._pdf_text_to_csv("room_id\tcapacity\nR1\t40")
    assert out.splitlines() == ["room_id,capacity", "R1,40"]


def test_malformed_pdf_is_a_readable_error():
    with pytest.raises(file_ingest.IngestError, match="PDF"):
        file_ingest.to_csv_bytes("x.pdf", b"%PDF-1.4 not really a pdf")


def test_image_reports_the_ocr_need():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, format="PNG")
    with pytest.raises(file_ingest.IngestError, match="OCR"):
        file_ingest.to_csv_bytes("scan.png", buf.getvalue())


def test_legacy_doc_points_to_supported_formats():
    with pytest.raises(file_ingest.IngestError, match="DOCX"):
        file_ingest.to_csv_bytes("old.doc", b"\xd0\xcf\x11\xe0")


def test_size_cap_and_empty():
    with pytest.raises(file_ingest.IngestError, match="too large"):
        file_ingest.to_csv_bytes("big.csv", b"x" * (file_ingest.MAX_BYTES + 1))
    with pytest.raises(file_ingest.IngestError, match="empty"):
        file_ingest.to_csv_bytes("empty.csv", b"")
