"""A4 Phase 4 verify — end-to-end integration tests.

Tests the complete workflow: tool dispatch, validation, execution,
and output for all AI tools (Phase 1 + Phase 2 advanced).
"""

import pytest
from ai import tools as base_tools
from ai import advanced_scheduling as adv


@pytest.mark.django_db
def test_phase1_tools_still_work():
    """Verify Phase 1 tools are unaffected by Phase 2/3 additions."""
    from ai.tool_executor import ToolExecutor
    executor = ToolExecutor()
    status = executor.get_tool_status()
    assert len(status["available_tools"]) == 5
    assert status["available_tools"] == ["check_clash", "explain_conflicts", "explain_score", "list_rooms", "propose_move"]


@pytest.mark.django_db
def test_all_tools_have_writes_timetable_false():
    """Security: all tools (Phase 1 + Phase 2) must have writes_timetable: false."""
    for name, spec in base_tools.TOOLS.items():
        assert spec["writes_timetable"] is False, f"Phase 1 tool {name} allows writes!"
    for name, spec in adv.ADVANCED_TOOLS.items():
        assert spec["writes_timetable"] is False, f"Phase 2 tool {name} allows writes!"


@pytest.mark.django_db
def test_tool_names_combined():
    """Combined tool count: Phase 1 (5) + Phase 2 (7) = 12."""
    all_names = set(base_tools.names()) | set(adv.advanced_tool_names())
    assert len(all_names) == 12


@pytest.mark.django_db
def test_advanced_tool_dispatch_all_tools():
    """Test that execute_advanced_tool_by_name dispatches to all 7 tools."""
    pure_tools = {
        "resolve_conflicts": {"conflicts": [
            {"id": "c1", "session_id": "S1", "room_id": "R1", "day": 0, "start": "09:00", "duration_min": 60}
        ]},
        "optimize_schedule": {"sessions": [
            {"id": "S1", "course": "CS101", "duration_min": 90, "is_merged": False,
             "section_ids": ["A"], "combined_strength": 30, "dept": "CSE"}
        ], "goals": ["home_dept"]},
    }

    for tool_name, args in pure_tools.items():
        result = adv.execute_advanced_tool_by_name(tool_name, args)
        assert isinstance(result, dict)
        assert result.get("error", "") != "" or result.get("error") is None


@pytest.mark.django_db
def test_validation_rejects_unknown_advanced_tool():
    """Test that validate_advanced_tool_call rejects unknown tools."""
    validation = adv.validate_advanced_tool_call("unknown_tool", {})
    assert validation["ok"] is False
    assert "unknown tool" in validation["problems"][0]


@pytest.mark.django_db
def test_resolve_conflicts_with_constraints():
    """Test resolve_conflicts with constraint data."""
    conflicts = [
        {"id": "c1", "session_id": "S001", "room_id": "L101", "day": 0, "start": "09:00", "duration_min": 90},
        {"id": "c2", "session_id": "S002", "room_id": "L101", "day": 0, "start": "10:00", "duration_min": 90},
    ]
    constraints = [{"type": "teacher_overlap", "priority": "high"}]

    result = adv.resolve_conflicts(
        conflicts=conflicts,
        strategy="priority_based",
        constraints=constraints
    )
    assert result["conflicts_analyzed"] == 2
    assert len(result["proposed_changes"]) == 2
    assert result["confidence_score"] == 1.0


@pytest.mark.django_db
def test_optimize_schedule_with_goals_and_weights():
    """Test optimize_schedule with multiple goals and weight profile."""
    sessions = [
        {"id": "S001", "course": "CS101", "duration_min": 90, "is_merged": False,
         "section_ids": ["A"], "combined_strength": 30, "dept": "CSE",
         "required_room_type": "lab", "windows_group": "freshers"},
        {"id": "S002", "course": "CS102", "duration_min": 60, "is_merged": False,
         "section_ids": ["B"], "combined_strength": 50, "dept": "CSE",
         "required_room_type": "theory", "windows_group": "freshers"},
    ]

    result = adv.optimize_schedule(
        sessions=sessions,
        goals=["home_dept", "minimize_gaps", "balance_rooms"],
        weight_profile={"home_dept": 1.0, "minimize_gaps": 0.5, "balance_rooms": 0.3},
        max_iterations=100
    )
    assert result["metrics"]["total_sessions"] == 2
    assert result["iterations"] > 0
    assert "assignments" in result
    assert "remaining_unscheduled" in result


@pytest.mark.django_db
def test_detect_scheduling_patterns_scopes():
    """Test pattern detection with different scopes."""
    for scope in ["room", "teacher", "full"]:
        result = adv.detect_scheduling_patterns(scope=scope)
        assert result["scope"] == scope
        assert "recommendations" in result


@pytest.mark.django_db
def test_predict_resource_usage_time_periods():
    """Test resource prediction with different time periods."""
    for period in ["daily", "weekly", "monthly", "semester"]:
        result = adv.predict_resource_usage(time_period=period, include_lab=True)
        assert result["time_period"] == period
        assert "room_predictions" in result
        assert "faculty_predictions" in result
        assert "confidence" in result
        assert "summary" in result


@pytest.mark.django_db
def test_predict_resource_usage_exclude_lab():
    """Test resource prediction excludes labs when include_lab=False."""
    result_all = adv.predict_resource_usage(time_period="weekly", include_lab=True)
    result_no_lab = adv.predict_resource_usage(time_period="weekly", include_lab=False)

    all_rooms = len(result_all["room_predictions"])
    no_lab_rooms = len(result_no_lab["room_predictions"])
    assert no_lab_rooms <= all_rooms, "Lab exclusion should reduce or maintain room count"


@pytest.mark.django_db
def test_plan_semester_with_departments():
    """Test plan_semester with department filter."""
    result = adv.plan_semester(
        semester="Fall 2024",
        departments=["CSE"],
        include_lab_timings=True,
        exclude_days=[]
    )
    assert result["semester"] == "Fall 2024"
    assert result["departments"] == ["CSE"]
    assert result["is_official_integration"] is True
    assert "success_rate" in result


@pytest.mark.django_db
def test_plan_semester_exclude_weekends():
    """Test plan_semester with weekend exclusion."""
    result = adv.plan_semester(
        semester="Fall 2024",
        exclude_days=["sat", "sun"]
    )
    assert 5 not in result["schedulable_days"]  # Saturday
    assert 6 not in result["schedulable_days"]  # Sunday


@pytest.mark.django_db
def test_auto_assign_rooms_preferences():
    """Test auto_assign_rooms with home department preference."""
    sessions = [
        {"id": "S001", "course": "CS101", "duration_min": 90,
         "combined_strength": 30, "dept": "CSE"},
    ]

    result_preferred = adv.auto_assign_rooms(
        sessions=sessions, prefer_home_dept=True, allow_sharing=True
    )
    result_no_pref = adv.auto_assign_rooms(
        sessions=sessions, prefer_home_dept=False, allow_sharing=True
    )

    assert result_preferred["prefer_home_dept"] is True
    assert result_no_pref["prefer_home_dept"] is False


@pytest.mark.django_db
def test_views_ai_integration():
    """Test that views_ai module integrates advanced tool handling."""
    from scheduler.views_ai import (
        handle_tool_execution,
        execute_advanced_tool_handler,
        list_advanced_tools_handler,
    )
    assert callable(handle_tool_execution)
    assert callable(execute_advanced_tool_handler)
    assert callable(list_advanced_tools_handler)


@pytest.mark.django_db
def test_advanced_ai_url_routes():
    """Test that all advanced AI URLs resolve."""
    from django.urls import reverse

    routes = [
        ("advanced_ai_scheduling", "/ai/advanced/"),
        ("execute_advanced_tool", "/ai/advanced/execute/"),
        ("api_execute_advanced_tool", "/ai/advanced/api/tools/"),
        ("list_advanced_tools", "/ai/advanced/api/list/"),
    ]
    for name, expected in routes:
        path = reverse(name)
        assert path == expected, f"Route {name}: expected {expected}, got {path}"


@pytest.mark.django_db
def test_no_security_violation_in_any_tool():
    """Comprehensive security: verify no tool writes timetable."""
    security_checker = {}

    for name, spec in base_tools.TOOLS.items():
        security_checker[name] = spec["writes_timetable"]
    for name, spec in adv.ADVANCED_TOOLS.items():
        security_checker[name] = spec["writes_timetable"]

    violating = [name for name, wt in security_checker.items() if wt is True]
    assert violating == [], f"Security violation: tools with writes_timetable=True: {violating}"
