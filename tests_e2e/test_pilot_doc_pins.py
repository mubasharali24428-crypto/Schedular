"""S9 — the pilot data request templates must match the importers' frozen headers.

The doc repeats two header lines so a human can fill a spreadsheet; this pin
fails the moment either side drifts, so the copy can never rot silently.
"""
import csv
import io
import re
from pathlib import Path

from scheduler.management.commands.import_rooms import HEADER as ROOMS_HEADER
from scheduler.management.commands.import_rooms import validate_row as validate_room
from scheduler.management.commands.import_sessions import HEADER as SESSIONS_HEADER
from scheduler.management.commands.import_sessions import validate_row as validate_session

DOC = Path(__file__).resolve().parents[1] / "docs" / "pilot_data_request.md"


def test_csv_templates_reuse_the_importers_headers():
    text = DOC.read_text()
    assert ",".join(ROOMS_HEADER) in text
    assert ",".join(SESSIONS_HEADER) in text


def test_doc_sample_rows_pass_the_real_import_validators():
    """Every ```csv block in the doc must be accepted row-for-row by its importer —
    a wrong sample sends the department office away with a rejected file."""
    blocks = re.findall(r"```csv\n(.*?)```", DOC.read_text(), re.S)
    seen = set()
    for block in blocks:
        reader = csv.DictReader(io.StringIO(block))
        if reader.fieldnames == ROOMS_HEADER:
            validator, template = validate_room, "rooms"
        elif reader.fieldnames == SESSIONS_HEADER:
            validator, template = validate_session, "sessions"
        else:
            continue
        seen.add(template)
        for i, row in enumerate(reader, start=2):
            _, reason = validator(row, i)
            assert not reason, f"{template} sample row rejected: {reason}"
    assert seen == {"rooms", "sessions"}
