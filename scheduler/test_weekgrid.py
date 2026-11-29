"""Phase A1 — weekgrid partial contract: blocks land on the right grid lines."""
from __future__ import annotations

from datetime import datetime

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


# --- Session 1, chunk 8: overlapping classes get lanes ------------------------

def _row(session, day, start, end, room="R1"):
    return {"session_id": session, "day": day, "start": start, "end": end, "room_id": room}


def _lane_fixture(days=5):
    rows = [
        _row("S1", 0, "09:00", "10:30", "R1"),
        _row("S2", 0, "10:00", "11:00", "R2"),
        _row("S3", 1, "09:00", "10:00", "R1"),
    ]
    return build_weekgrid(rows, {"S1": "Algebra", "S2": "Biology", "S3": "Chemistry"},
                          {"R1": "theory", "R2": "theory"}, days=days)


def test_overlapping_classes_take_separate_lanes_and_other_days_are_unaffected():
    grid = _lane_fixture()
    by_title = {b["title"]: b for b in grid["blocks"]}
    monday = [by_title["Algebra"], by_title["Biology"]]
    assert sorted(b["lane"] for b in monday) == [0, 1]
    assert all(b["lanes"] == 2 for b in monday)
    tuesday = by_title["Chemistry"]
    assert (tuesday["lane"], tuesday["lanes"]) == (0, 1)      # a Monday clash must not shrink Tuesday
    for block in grid["blocks"]:                              # the fields the markup is driven by
        for key in ("day", "row", "span", "title"):
            assert key in block, key


def test_back_to_back_classes_share_a_lane_and_overlap_is_by_range_not_start_time():
    rows = [_row("A", 0, "09:00", "10:00"), _row("B", 0, "10:00", "11:00"),   # touching, not overlapping
            _row("C", 0, "09:30", "10:30")]                                   # overlaps both
    grid = build_weekgrid(rows, {"A": "A", "B": "B", "C": "C"}, {"R1": "theory"})
    lanes = {b["title"]: b["lane"] for b in grid["blocks"]}
    assert lanes["A"] == 0 and lanes["C"] == 1 and lanes["B"] == 0   # B reuses lane 0 once A ends
    assert {b["lanes"] for b in grid["blocks"]} == {2}


def test_lanes_do_not_drop_or_reorder_blocks_and_honour_a_seven_day_grid():
    rows = [_row("S1", 5, "09:00", "10:00"), _row("S2", 5, "09:00", "10:00"),    # Saturday clash
            _row("S3", 6, "09:00", "10:00")]                                       # Sunday
    grid = build_weekgrid(rows, {}, {}, days=7)
    assert [b["session_id"] for b in grid["blocks"]] == ["S1", "S2", "S3"]
    sat = [b for b in grid["blocks"] if b["day"] == 5]
    assert sorted(b["lane"] for b in sat) == [0, 1] and {b["lanes"] for b in sat} == {2}
    sun = next(b for b in grid["blocks"] if b["day"] == 6)
    assert (sun["lane"], sun["lanes"]) == (0, 1)
    assert len(grid["days"]) == 7
    # the default 5-day call still drops the weekend, as before
    assert build_weekgrid(rows, {}, {})["blocks"] == []


def test_lane_properties_render_on_both_grids_without_disturbing_the_placement():
    grid = _lane_fixture()
    html = render_to_string("partials/weekgrid.html", {"grid": grid})
    assert html.count("wg-block") >= 3
    assert "--lane: 0; --lanes: 2;" in html and "--lane: 1; --lanes: 2;" in html and "--lane: 0; --lanes: 1;" in html
    assert "grid-column: 2; grid-row: 4 / span 3;" in html     # 09:00 Monday, 90 minutes: untouched
    draft = render_to_string("partials/draft_grid.html", {
        "grid": grid, "version": type("V", (), {"pk": 1, "updated_at": datetime(2026, 1, 1)})(),
        "can_write": True, "profiles": {}, "weights": {}, "weight_explanations": [], "days": [],
    })
    assert draft.count('class="wg-block') == 3 and "--lane: 1; --lanes: 2;" in draft
    assert 'class="wg-drop"' in draft                           # drop cells exist and carry no lane
    assert "wg-drop" not in "".join(l for l in draft.splitlines() if "--lane" in l)
