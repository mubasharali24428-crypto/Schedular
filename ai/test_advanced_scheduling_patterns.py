"""Pure pattern helpers in ai/advanced_scheduling.py (assignment objects in, plain dicts out)."""
from types import SimpleNamespace as A

from ai.advanced_scheduling import (
    analyze_peak_usage, detect_schedule_gaps, generate_pattern_recommendations)


def _a(room, day, start, end):
    return A(room_id=room, day=day, start=start, end=end)


def test_gap_detection_reports_only_idle_blocks_of_an_hour_or_more():
    gaps = detect_schedule_gaps([_a("R1", 0, "09:00", "10:00"),   # 08:00-09:00 idle = 60 min
                                 _a("R1", 0, "10:30", "11:30"),   # 30 min idle: ignored
                                 _a("R1", 0, "14:00", "15:00")])  # 11:30-14:00 idle = 150 min
    assert [(g["start"], g["end"], g["gap_minutes"]) for g in gaps] == [
        ("08:00", "09:00", 60), ("11:30", "14:00", 150)]
    assert {g["room"] for g in gaps} == {"R1"} and gaps[0]["day"] == "Mon"


def test_gap_detection_handles_overlap_and_empty_input():
    assert detect_schedule_gaps([]) == [] and detect_schedule_gaps(None) == []
    # second block starts inside the first: no phantom gap
    assert detect_schedule_gaps([_a("R", 1, "08:00", "11:00"), _a("R", 1, "09:00", "10:00")]) == []


def test_peak_usage_counts_each_session_once_per_hour():
    usage = analyze_peak_usage([_a("R1", 0, "11:00", "12:00"), _a("R2", 0, "11:00", "12:00"),
                                _a("R3", 1, "11:00", "13:00")])
    top = usage["peak_hours"][0]
    assert top == {"hour": "11:00", "session_count": 3}   # was 6 when half-hour slots were counted
    assert usage["utilization_by_day"] == {"Mon": 2, "Tue": 1}


def test_peak_usage_empty():
    assert analyze_peak_usage([]) == {"peak_hours": [], "low_usage_hours": [], "utilization_by_day": {}}


def test_recommendations_cover_each_signal_and_default_to_healthy():
    recs = generate_pattern_recommendations({
        "gaps": [{"room": "R9", "gap_minutes": 150}, {"room": "R1", "gap_minutes": 60}],
        "room_patterns": [{"type": "warning", "metric": "overutilization", "rooms": ["R2"]}],
        "teacher_patterns": [{"type": "warning", "metric": "workload_imbalance", "description": "T1 overloaded"}],
        "peak_usage": {"peak_hours": [{"hour": "11:00", "session_count": 6}]},
    })
    kinds = [r["type"] for r in recs]
    assert kinds == ["optimization", "resource_allocation", "workload", "scheduling"]
    assert "R9" in recs[0]["description"] and "R1" not in recs[0]["description"]
    healthy = generate_pattern_recommendations({})
    assert len(healthy) == 1 and healthy[0]["priority"] == "low"
    # exactly 5 sessions is not "high concentration"
    assert generate_pattern_recommendations(
        {"peak_usage": {"peak_hours": [{"hour": "11:00", "session_count": 5}]}})[0]["priority"] == "low"
