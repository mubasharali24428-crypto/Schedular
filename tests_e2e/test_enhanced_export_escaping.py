"""H-1: the enhanced PDF renderer interpolated `session_id` raw while every
sibling field was escaped. A session code is user-supplied (the extra-class form
posts `extra_code`, the write API posts `code`, the importer posts `session_id`)
and is validated only as "non-empty", so markup in a code reaches a `text/html`
response.

These tests feed a markup-bearing code through the REAL exporter, which is the
only way to catch a missing `escape()` in an f-string.
"""
from __future__ import annotations

from export.enhanced import build_professional_pdf_html

MARKUP = "<svg onload=alert(1)>"
XSS_ROWS = [{
    "session_id": MARKUP, "course": f"{MARKUP} course", "day": 0, "start": "09:00",
    "end": "10:30", "room": MARKUP, "teacher": MARKUP, "duration_min": 90,
    "is_merged": False, "section_ids": [MARKUP], "combined_strength": 45,
}]


def _html():
    return build_professional_pdf_html([dict(r) for r in XSS_ROWS], version="2026-FALL/CSE")


def test_no_field_reaches_the_document_unescaped():
    body = _html()
    assert MARKUP not in body, "a raw session code became live markup in the export"
    assert body.count("&lt;svg onload=alert(1)&gt;") >= 1


def test_the_escaping_is_not_double_applied():
    # `&amp;lt;` would mean we escaped an already-escaped value somewhere.
    assert "&amp;lt;svg" not in _html()
