"""S9 — the pilot data request templates must match the importers' frozen headers.

The doc repeats two header lines so a human can fill a spreadsheet; this pin
fails the moment either side drifts, so the copy can never rot silently.
"""
from pathlib import Path

from scheduler.management.commands.import_rooms import HEADER as ROOMS_HEADER
from scheduler.management.commands.import_sessions import HEADER as SESSIONS_HEADER

DOC = Path(__file__).resolve().parents[1] / "docs" / "pilot_data_request.md"


def test_csv_templates_reuse_the_importers_headers():
    text = DOC.read_text()
    assert ",".join(ROOMS_HEADER) in text
    assert ",".join(SESSIONS_HEADER) in text
