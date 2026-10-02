"""Phase A1 — weekgrid partial contract: blocks land on the right grid lines."""
from __future__ import annotations

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.template.loader import render_to_string  # noqa: E402


def _grid():
    return {
        "days": [{"index": i, "name": n} for i, n in enumerate(["Mon", "Tue", "Wed", "Thu", "Fri"])],
        "slots": ["08:00", "08:30", "09:00"],
        "blocks": [{
            "day": 0, "row": 2, "span": 2, "title": "CS101", "subtitle": "R101 · t1",
            "kind": "theory", "merged": False, "substitute": None, "url": None,
        }],
    }


def test_block_position_and_content():
    html = render_to_string("partials/weekgrid.html", {"grid": _grid()})
    assert "grid-column: 2; grid-row: 2 / span 2;" in html
    assert "CS101" in html and "wg-theory" in html


def test_kinds_and_badges():
    grid = _grid()
    grid["blocks"] = [{
        "day": 2, "row": 1, "span": 4, "title": "LAB", "subtitle": "L1",
        "kind": "lab", "merged": True, "substitute": "t9", "url": "/x/"}]
    html = render_to_string("partials/weekgrid.html", {"grid": grid})
    assert "wg-lab" in html and "wg-merged" in html and "sub: t9" in html
    assert 'href="/x/"' in html
