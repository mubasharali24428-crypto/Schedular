"""Phase A1 — weekgrid partial contract: blocks land on the right grid lines."""
from __future__ import annotations

from django.template.loader import render_to_string

from scheduler.views_ui import build_weekgrid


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
    # A class name is not a carrier: a lab must say "lab" in words and in the
    # accessible name, or colour alone is doing the meaning.
    assert '<span class="wg-kind-badge">lab</span>' in html
    assert "(lab)" in html


def test_build_weekgrid_positions_and_enriches():
    rows = [
        {"session_id": "S1", "day": 0, "start": "11:00", "end": "12:30",
         "room_id": "R1", "substitute_teacher": None},
        {"session_id": "SX", "day": 6, "start": "09:00", "end": "10:00",
         "room_id": "R1", "substitute_teacher": None},  # Sunday: dropped
    ]
    grid = build_weekgrid(rows, {"S1": "CS101"}, {"R1": "lab"})
    assert len(grid["slots"]) == 20 and grid["slots"][0] == "08:00"
    (block,) = grid["blocks"]
    assert (block["day"], block["row"], block["span"]) == (0, 8, 3)
    assert block["title"] == "CS101" and block["kind"] == "lab"


def test_build_weekgrid_surfaces_room_display_names():
    rows = [
        {"session_id": "S1", "day": 0, "start": "11:00", "end": "12:00", "room_id": "F1-R01"},
        {"session_id": "S2", "day": 1, "start": "11:00", "end": "12:00", "room_id": "R101"},
    ]
    grid = build_weekgrid(rows, {"S1": "A", "S2": "B"}, {"F1-R01": "theory", "R101": "theory"},
                          room_names={"F1-R01": "First-floor room 1", "R101": "R101"})
    named = {b["room_id"]: b for b in grid["blocks"]}
    # A real display name replaces the code in the subtitle; a name equal to the
    # code (or absent) keeps the code, so nothing is shown twice.
    assert "First-floor room 1" in named["F1-R01"]["subtitle"]
    assert named["F1-R01"]["room_name"] == "First-floor room 1"
    assert named["R101"]["subtitle"].endswith("· R101")
    assert named["R101"]["room_name"] == "R101"
