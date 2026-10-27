"""ai/visuals: engine output -> chart spec. Pure transforms, no DB."""
from __future__ import annotations

from ai import visuals


def test_utilisation_chart_sorts_caps_and_labels():
    util = {f"R{i}": {"pct": i * 5.0} for i in range(20)}
    summary = {"rooms_used": 20, "rooms_empty": 0, "mean_pct": 47.5, "min_room": "R0"}
    spec = visuals.utilisation_chart(util, summary, limit=15)
    assert spec["kind"] == "bar"
    assert spec["total"] == 20 and spec["shown"] == 15
    assert len(spec["rows"]) == 15
    assert spec["rows"][0]["label"] == "R19"          # highest first
    assert spec["rows"][0]["pct"] == 95.0
    assert "20 of 20 rooms in use" in spec["subtitle"]


def test_utilisation_chart_uses_display_names():
    spec = visuals.utilisation_chart({"R1": {"pct": 10.0}},
                                     {"rooms_used": 1, "mean_pct": 10.0,
                                      "rooms_empty": 0, "min_room": "R1"},
                                     names={"R1": "Lecture Hall A"})
    assert spec["rows"][0]["label"] == "Lecture Hall A"


def test_capacity_chart_is_the_empty_seat_complement():
    report = {"overall_pct": 40, "rooms": [{"room": "R1", "type": "theory",
                                            "minutes": 60, "pct": 25}]}
    spec = visuals.capacity_chart(report)
    assert spec["rows"][0]["value"] == 75.0
    assert spec["rows"][0]["display"] == "75% empty"


def test_weekgrid_visual_passes_the_grid_through():
    grid = {"days": [], "slots": [], "blocks": []}
    spec = visuals.weekgrid_visual(grid, title="W", subtitle="s")
    assert spec["kind"] == "grid" and spec["grid"] is grid


def _row(session, room, day, start, end):
    return {"session_id": session, "room_id": room, "day": day,
            "start": start, "end": end}


def test_find_clashes_detects_overlap_only():
    clean = [_row("A", "R1", 0, "09:00", "10:00"), _row("B", "R1", 0, "10:00", "11:00")]
    assert visuals.find_clashes(clean) == []
    dirty = [_row("A", "R1", 0, "09:00", "10:30"), _row("B", "R1", 0, "10:00", "11:00")]
    clashes = visuals.find_clashes(dirty)
    assert len(clashes) == 1 and {clashes[0]["a"], clashes[0]["b"]} == {"A", "B"}


def test_find_clashes_separates_rooms_and_days():
    rows = [_row("A", "R1", 0, "09:00", "10:00"), _row("B", "R2", 0, "09:00", "10:00"),
            _row("C", "R1", 1, "09:00", "10:00")]
    assert visuals.find_clashes(rows) == []


def test_clash_chart_counts_and_breakdown():
    rows = [_row("A", "R1", 0, "09:00", "11:00"), _row("B", "R1", 0, "10:00", "12:00")]
    spec = visuals.clash_chart(rows, unassigned=3, label="F24/CSE")
    stats = {s["label"]: s["value"] for s in spec["stats"]}
    assert stats["Double-bookings"] == "1"
    assert stats["Rooms affected"] == "1"
    assert stats["Sessions unplaced"] == "3"
    assert spec["rows"][0]["label"] == "R1"


def test_spec_to_svg_bar_and_stat_are_valid_documents():
    bar = visuals.utilisation_chart({"R1": {"pct": 40.0}},
                                    {"rooms_used": 1, "mean_pct": 40.0,
                                     "rooms_empty": 0, "min_room": "R1"})
    svg = visuals.spec_to_svg(bar)
    assert svg.startswith("<svg") and svg.rstrip().endswith("</svg>")
    assert "Room utilisation" in svg and "40.0%" in svg


def test_spec_to_svg_escapes_markup():
    bar = visuals.utilisation_chart({"<b>": {"pct": 5.0}},
                                    {"rooms_used": 1, "mean_pct": 5.0,
                                     "rooms_empty": 0, "min_room": "<b>"})
    assert "<b>" not in visuals.spec_to_svg(bar)
    assert "&lt;b&gt;" in visuals.spec_to_svg(bar)


def test_spec_to_svg_rejects_grid():
    import pytest
    with pytest.raises(ValueError):
        visuals.spec_to_svg(visuals.weekgrid_visual({"blocks": []}))


def test_spec_to_csv_bar_and_grid():
    bar = visuals.capacity_chart({"overall_pct": 40,
                                  "rooms": [{"room": "R1", "type": "theory",
                                             "minutes": 60, "pct": 25}]})
    assert visuals.spec_to_csv(bar).splitlines()[0] == "label,value,display"
    assert "R1,75,75% empty" in visuals.spec_to_csv(bar)
    grid = {"blocks": [{"day": 0, "row": 2, "span": 3, "title": "CS101",
                        "subtitle": "R1", "kind": "theory"}]}
    csv = visuals.spec_to_csv(visuals.weekgrid_visual(grid))
    assert csv.splitlines()[0] == "day,start_slot,span,title,subtitle,kind"
    assert "0,2,3,CS101,R1,theory" in csv


def test_chart_partial_renders_bar_svg():
    from django.template.loader import render_to_string
    spec = visuals.capacity_chart({"overall_pct": 40,
                                   "rooms": [{"room": "R1", "type": "theory",
                                              "minutes": 60, "pct": 25}]})
    html = render_to_string("partials/chart.html",
                            {"spec": spec, "svg": visuals.spec_to_svg(spec)})
    assert "<svg" in html and "Capacity balance" in html


def test_chart_partial_renders_grid_via_weekgrid():
    from django.template.loader import render_to_string
    grid = {"days": [{"index": 0, "name": "Mon"}], "slots": ["08:00"],
            "blocks": [{"day": 0, "row": 0, "span": 1, "title": "CS101",
                        "subtitle": "R1", "kind": "theory", "merged": False,
                        "substitute": None, "url": None}]}
    html = render_to_string("partials/chart.html",
                            {"spec": visuals.weekgrid_visual(grid), "svg": ""})
    assert "CS101" in html and "assistant-chart" in html


def test_detect_visual_intent_requires_verb_and_topic():
    assert visuals.detect_visual_intent("show me a utilisation chart") == "utilisation"
    assert visuals.detect_visual_intent("plot the capacity balance") == "capacity"
    assert visuals.detect_visual_intent("draw the week grid") == "grid"
    assert visuals.detect_visual_intent("any clashes? visualise them") == "clashes"
    # ordinary scheduling chat must not trigger a chart
    assert visuals.detect_visual_intent("move CS101 to room R2") is None
    assert visuals.detect_visual_intent("what is the utilisation?") is None  # no verb
    assert visuals.detect_visual_intent("show me something") is None          # no topic


def test_parse_threshold_reads_under_and_over():
    assert visuals.parse_threshold("show rooms under 50% used") == {"op": "max", "value": 50}
    assert visuals.parse_threshold("above 80 %") == {"op": "min", "value": 80}
    assert visuals.parse_threshold("at least 65") == {"op": "min", "value": 65}
    assert visuals.parse_threshold("show capacity") is None


def test_utilisation_chart_applies_a_max_filter():
    util = {f"R{i}": {"pct": float(i * 20)} for i in range(5)}   # 0,20,40,60,80
    summary = {"rooms_used": 5, "mean_pct": 40.0, "rooms_empty": 0, "min_room": "R0"}
    spec = visuals.utilisation_chart(util, summary, max_pct=50)
    assert all(r["pct"] < 50 for r in spec["rows"]) and spec["rows"]
    assert "under 50%" in spec["subtitle"]



