"""A4 Phase 3 verify — advanced scheduling tools: pure logic tests.

Tests the advanced AI scheduling functions with sample data,
without requiring Django DB setup. All tools must be deterministic
and not raise on edge cases.
"""

import pytest

from ai import advanced_scheduling as adv


SAMPLE_CONFLICTS = [
    {"id": "c1", "session_id": "S001", "room_id": "L101", "day": 0, "start": "09:00", "duration_min": 60},
    {"id": "c2", "session_id": "S002", "room_id": "T201", "day": 0, "start": "09:30", "duration_min": 90},
]

SAMPLE_SESSIONS = [
    {"id": "S001", "course": "CS101", "duration_min": 90, "is_merged": False,
     "section_ids": ["A"], "combined_strength": 30, "teacher_id": "t1",
     "required_room_type": "lab", "windows_group": "freshers", "dept": "CSE"},
    {"id": "S002", "course": "CS102", "duration_min": 60, "is_merged": False,
     "section_ids": ["B"], "combined_strength": 50, "teacher_id": "t2",
     "required_room_type": "theory", "windows_group": "freshers", "dept": "CSE"},
]

SAMPLE_WEIGHTS = {
    "home_dept": 1.0,
    "minimize_gaps": 0.5,
    "balance_rooms": 0.3,
}


def test_resolve_conflicts_basic():
    """Test basic conflict resolution."""
    result = adv.resolve_conflicts(
        conflicts=SAMPLE_CONFLICTS,
        strategy="priority_based"
    )
    assert result["conflicts_analyzed"] == 2
    assert len(result["proposed_changes"]) == 2
    assert result["confidence_score"] == 1.0
    assert all(p["action"] in ("change_room", "move_time", "move_day") for p in result["proposed_changes"])


def test_resolve_conflicts_empty():
    """Test conflict resolution with no conflicts."""
    result = adv.resolve_conflicts(conflicts=[])
    assert result["conflicts_analyzed"] == 0
    assert result["proposed_changes"] == []
    assert result["confidence_score"] == 0.0


def test_resolve_conflicts_minimize_disruption():
    """Test minimize_disruption strategy."""
    result = adv.resolve_conflicts(
        conflicts=SAMPLE_CONFLICTS,
        strategy="minimize_disruption"
    )
    assert result["strategy"] == "minimize_disruption"
    assert len(result["proposed_changes"]) == 2


def test_resolve_conflicts_balanced():
    """Test balanced strategy."""
    result = adv.resolve_conflicts(
        conflicts=SAMPLE_CONFLICTS,
        strategy="balanced"
    )
    assert result["strategy"] == "balanced"
    assert result["confidence_score"] > 0


def test_optimize_schedule_basic():
    """Test basic schedule optimization."""
    result = adv.optimize_schedule(
        sessions=SAMPLE_SESSIONS,
        goals=["home_dept", "minimize_gaps"],
        weight_profile=SAMPLE_WEIGHTS,
        max_iterations=100
    )
    assert result["metrics"]["total_sessions"] == 2
    assert result["iterations"] > 0
    assert "assignments" in result
    assert "metrics" in result
    assert result["metrics"]["success_rate"] > 0


def test_optimize_schedule_empty_sessions():
    """Test optimization with no sessions."""
    result = adv.optimize_schedule(
        sessions=[],
        goals=["home_dept"]
    )
    assert result["metrics"]["total_sessions"] == 0
    assert result["metrics"]["success_rate"] == 0.0


def test_optimize_schedule_no_goals():
    """Test optimization with no goals."""
    result = adv.optimize_schedule(
        sessions=SAMPLE_SESSIONS,
        goals=[]
    )
    assert result["metrics"]["total_sessions"] == 2
    assert "total_score" in result


def test_find_optimal_slot_uses_singular():
    """The singular find_optimal_slot exists and works with assignments dict."""
    assignments = {}
    session = SAMPLE_SESSIONS[0]
    slot = adv.find_optimal_slot(session, assignments, ["home_dept"])
    assert slot is not None
    assert slot["session_id"] == "S001"
    assert slot["day"] in (0, 1, 2, 3, 4)
    assert "start" in slot and "end" in slot


def test_find_optimal_slot_no_available_slot():
    """Test finding slot when none available."""
    session = SAMPLE_SESSIONS[0]
    assignments = {}
    for day in range(5):  # Mon-Fri (schedulable days)
        for start in range(480, 1080, 30):  # 08:00-18:00
            end = start + session["duration_min"]
            if end <= 1080:
                assignments[f"block-{day}-{start}"] = {
                    "day": day, "start": f"{start//60:02d}:{start%60:02d}",
                    "end": f"{end//60:02d}:{end%60:02d}", "part_index": 0,
                }
    slot = adv.find_optimal_slot(session, assignments, ["home_dept"])
    assert slot is None


def test_validate_advanced_tool_call_valid():
    """Test validation accepts valid tool calls."""
    validation = adv.validate_advanced_tool_call("resolve_conflicts", {
        "conflicts": SAMPLE_CONFLICTS
    })
    assert validation["ok"] is True
    assert validation["tool"] is not None


def test_validate_advanced_tool_call_missing_required():
    """Test validation rejects missing required args."""
    validation = adv.validate_advanced_tool_call("resolve_conflicts", {})
    assert validation["ok"] is False
    assert any("conflicts" in p for p in validation["problems"])


def test_validate_advanced_tool_call_unknown_tool():
    """Test validation rejects unknown tool names."""
    validation = adv.validate_advanced_tool_call("nonexistent_tool", {})
    assert validation["ok"] is False
    assert "unknown tool" in validation["problems"][0]


def test_validate_advanced_tool_call_type_errors():
    """Test validation rejects type mismatches."""
    validation = adv.validate_advanced_tool_call("resolve_conflicts", {
        "conflicts": "not a list"
    })
    assert validation["ok"] is False
    assert any("conflicts" in p and "list" in p for p in validation["problems"])


def test_validate_advanced_tool_call_choices():
    """Test validation rejects invalid choice values."""
    validation = adv.validate_advanced_tool_call("resolve_conflicts", {
        "conflicts": [],
        "resolution_strategy": "invalid_strategy"
    })
    assert validation["ok"] is False
    assert any("resolution_strategy" in p for p in validation["problems"])


def test_advanced_tool_names():
    """Test tool name listing."""
    names = adv.advanced_tool_names()
    assert "resolve_conflicts" in names
    assert "optimize_schedule" in names
    assert "plan_semester" in names
    assert "auto_assign_rooms" in names
    assert "find_optimal_slots" in names
    assert "detect_scheduling_patterns" in names
    assert "predict_resource_usage" in names
    assert names == sorted(names)


def test_describe_advanced_tools():
    """Test tool description generation."""
    descriptions = adv.describe_advanced_tools()
    assert len(descriptions) == 7
    for desc in descriptions:
        assert "(" in desc
        assert ")" in desc


def test_advanced_tools_all_have_writes_timetable_false():
    """All advanced tools must have writes_timetable: false (security constraint)."""
    for name, spec in adv.ADVANCED_TOOLS.items():
        assert spec["writes_timetable"] is False, f"{name} allows writes_timetable!"


def test_execute_advanced_tool_by_name_invalid():
    """Test execution of unknown tool returns error."""
    result = adv.execute_advanced_tool_by_name("nonexistent", {})
    assert "error" in result
    assert "Unknown tool" in result["error"]


@pytest.mark.django_db
def test_execute_advanced_tool_by_name_all_valid():
    """Test execution of all valid tools doesn't raise."""
    pure_tools = ["resolve_conflicts", "optimize_schedule", "detect_scheduling_patterns", "predict_resource_usage"]
    for tool_name in pure_tools:
        result = adv.execute_advanced_tool_by_name(tool_name, {})
        assert isinstance(result, dict)
        assert "error" not in result or "Unknown tool" not in result.get("error", "")
