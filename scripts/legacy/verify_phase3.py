#!/usr/bin/env python
"""
Verification script for Phase 3 — Advanced AI Scheduling Integration.

Tests the complete integration of the advanced AI scheduling system:
1. Tool validation and execution dispatch
2. DB-backed pattern detection (empty DB, handles gracefully)
3. DB-backed resource prediction (empty DB, handles gracefully)
4. Plan semester integration with solver
5. Auto-assign rooms with DB queries
6. URL routing for advanced AI endpoints
7. Security: all advanced tools have writes_timetable: false

Named verify: `python verify_phase3.py`
"""

import os
import sys
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

django.setup()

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


def test_advanced_tool_specs():
    """Test that all 7 advanced tools are properly defined."""
    print("🧪 Testing Advanced Tool Specifications...")

    assert len(adv.ADVANCED_TOOLS) == 7, f"Expected 7 advanced tools, got {len(adv.ADVANCED_TOOLS)}"

    expected_tools = ["resolve_conflicts", "optimize_schedule", "plan_semester",
                      "auto_assign_rooms", "find_optimal_slots",
                      "detect_scheduling_patterns", "predict_resource_usage"]
    for tool_name in expected_tools:
        assert tool_name in adv.ADVANCED_TOOLS, f"Tool {tool_name} should be defined"
        tool = adv.ADVANCED_TOOLS[tool_name]
        assert tool["writes_timetable"] is False, f"Tool {tool_name} must have writes_timetable: false"
        assert "summary" in tool, f"Tool {tool_name} should have a summary"
        assert "args" in tool, f"Tool {tool_name} should have args"
        print(f"   ✓ {tool_name}: writes_timetable=False, validated")

    return True


def test_all_tools_security_constraint():
    """Verify security constraint: no advanced tool writes the timetable."""
    print("🧪 Testing Security Constraint (writes_timetable: false)...")

    for name, spec in adv.ADVANCED_TOOLS.items():
        assert spec["writes_timetable"] is False, f"SECURITY VIOLATION: {name} allows writes_timetable!"
        print(f"   ✓ {name}: writes_timetable=False (secure)")

    return True


def test_resolve_conflicts_integration():
    """Test resolve_conflicts with realistic conflict data."""
    print("🧪 Testing Conflict Resolution Integration...")

    result = adv.resolve_conflicts(
        conflicts=SAMPLE_CONFLICTS,
        strategy="priority_based",
        constraints=[]
    )
    assert result["conflicts_analyzed"] == 2
    assert result["strategy"] == "priority_based"
    assert len(result["proposed_changes"]) > 0
    assert "confidence_score" in result
    print(f"   ✓ Resolved {result['conflicts_analyzed']} conflicts")
    print(f"   ✓ Confidence score: {result['confidence_score']}")
    print(f"   ✓ Proposed {len(result['proposed_changes'])} changes")

    return True


def test_optimize_schedule_integration():
    """Test optimize_schedule with realistic session data."""
    print("🧪 Testing Schedule Optimization Integration...")

    result = adv.optimize_schedule(
        sessions=SAMPLE_SESSIONS,
        goals=["home_dept", "minimize_gaps"],
        constraints=[],
        weight_profile={"home_dept": 1.0, "minimize_gaps": 0.5},
        max_iterations=500
    )
    assert "metrics" in result
    assert result["metrics"]["total_sessions"] == 2
    assert result["iterations"] > 0
    print(f"   ✓ Optimized {result['metrics']['total_sessions']} sessions in {result['iterations']} iterations")
    print(f"   ✓ Success rate: {result['metrics']['success_rate']:.1%}")

    return True


def test_pattern_detection_db_agnostic():
    """Test that pattern detection works even with empty DB (graceful degradation)."""
    print("🧪 Testing Pattern Detection (DB-agnostic)...")

    # Empty DB — should not raise
    result = adv.execute_advanced_tool_by_name(
        "detect_scheduling_patterns",
        {"scope": "full"}
    )
    assert "scope" in result
    assert "room_patterns" in result
    assert "teacher_patterns" in result
    assert "gaps" in result
    assert "peak_usage" in result
    assert "recommendations" in result
    print(f"   ✓ Pattern detection handles empty DB gracefully")
    print(f"   ✓ Room patterns: {len(result['room_patterns'])}")
    print(f"   ✓ Recommendations: {len(result['recommendations'])}")

    return True


def test_resource_prediction_db_agnostic():
    """Test that resource prediction works even with empty DB (graceful degradation)."""
    print("🧪 Testing Resource Prediction (DB-agnostic)...")

    result = adv.execute_advanced_tool_by_name(
        "predict_resource_usage",
        {"time_period": "weekly", "include_lab": True}
    )
    assert "time_period" in result
    assert "room_predictions" in result
    assert "faculty_predictions" in result
    assert "confidence" in result
    assert "summary" in result
    print(f"   ✓ Resource prediction handles empty DB gracefully")
    print(f"   ✓ Confidence: {result['confidence']}")
    print(f"   ✓ Summary: {result['summary']}")

    return True


def test_plan_semester_integration():
    """Test that plan_semester works with empty DB (graceful degradation)."""
    print("🧪 Testing Plan Semester Integration (DB-agnostic)...")

    result = adv.execute_advanced_tool_by_name(
        "plan_semester",
        {"semester": "Fall 2024", "departments": [], "include_lab_timings": True}
    )
    assert "semester" in result
    assert "assignments" in result
    assert "unplaced_sessions" in result
    assert "conflicts" in result
    assert "success_rate" in result
    assert "is_official_integration" in result
    assert result["is_official_integration"] is True
    print(f"   ✓ Plan semester handles empty DB gracefully")
    print(f"   ✓ Total sessions: {result['total_sessions']}")
    print(f"   ✓ Success rate: {result['success_rate']:.1%}")

    return True


def test_auto_assign_rooms_integration():
    """Test that auto_assign_rooms works with empty DB (graceful degradation)."""
    print("🧪 Testing Auto-Assign Rooms Integration (DB-agnostic)...")

    result = adv.execute_advanced_tool_by_name(
        "auto_assign_rooms",
        {"sessions": SAMPLE_SESSIONS, "prefer_home_dept": True, "allow_sharing": True}
    )
    assert "assignments" in result
    assert "unassigned" in result
    assert "total_sessions" in result
    assert "total_assigned" in result
    print(f"   ✓ Auto-assign rooms handles DB gracefully")
    print(f"   ✓ Assigned: {result['total_assigned']}/{result['total_sessions']}")

    return True


def test_execute_tool_dispatcher():
    """Test that execute_advanced_tool_by_name dispatches to all implementations."""
    print("🧪 Testing Tool Dispatcher...")

    # Pure tools (no DB access)
    pure_tools = ["resolve_conflicts", "optimize_schedule"]
    for tool_name in pure_tools:
        args = {}
        if tool_name == "resolve_conflicts":
            args = {"conflicts": SAMPLE_CONFLICTS}
        elif tool_name == "optimize_schedule":
            args = {"sessions": SAMPLE_SESSIONS, "goals": ["home_dept"]}

        result = adv.execute_advanced_tool_by_name(tool_name, args)
        assert isinstance(result, dict), f"Tool {tool_name} should return a dict"
        assert "error" not in result or "Unknown tool" not in result.get("error", "")
        print(f"   ✓ {tool_name}: dispatched correctly")

    return True


def test_url_routing():
    """Test that advanced AI URL routes are properly configured."""
    print("🧪 Testing URL Routing...")

    from django.urls import reverse, resolve

    urls = [
        ("advanced_ai_scheduling", "/ai/advanced/"),
        ("execute_advanced_tool", "/ai/advanced/execute/"),
        ("api_execute_advanced_tool", "/ai/advanced/api/tools/"),
        ("list_advanced_tools", "/ai/advanced/api/list/"),
    ]

    for name, expected_path in urls:
        path = reverse(name)
        assert path == expected_path, f"URL for {name} should be {expected_path}, got {path}"
        print(f"   ✓ {name}: {path}")

    return True


def test_view_imports():
    """Test that advanced AI views import correctly."""
    print("🧪 Testing View Imports...")

    from scheduler.views_advanced_ai import advanced_ai_scheduling, execute_advanced_tool
    from scheduler.views_advanced_ai_api import list_advanced_tools, execute_advanced_tool as api_execute
    print("   ✓ scheduler.views_advanced_ai: imported OK")
    print("   ✓ scheduler.views_advanced_ai_api: imported OK")

    return True


def run_all_tests():
    """Run all Phase 3 verification tests."""
    print("🚀 Starting Phase 3 — Advanced AI Scheduling Integration Verification")
    print("=" * 60)

    tests = [
        ("Advanced Tool Specifications", test_advanced_tool_specs),
        ("Security Constraint (writes_timetable: false)", test_all_tools_security_constraint),
        ("Conflict Resolution Integration", test_resolve_conflicts_integration),
        ("Schedule Optimization Integration", test_optimize_schedule_integration),
        ("Pattern Detection (DB-agnostic)", test_pattern_detection_db_agnostic),
        ("Resource Prediction (DB-agnostic)", test_resource_prediction_db_agnostic),
        ("Plan Semester Integration (DB-agnostic)", test_plan_semester_integration),
        ("Auto-Assign Rooms Integration (DB-agnostic)", test_auto_assign_rooms_integration),
        ("Tool Dispatcher", test_execute_tool_dispatcher),
        ("URL Routing", test_url_routing),
        ("View Imports", test_view_imports),
    ]

    passed = 0
    failed = 0

    for test_name, test_func in tests:
        print(f"\n📋 Running: {test_name}")
        try:
            test_func()
            print(f"   ✅ PASSED")
            passed += 1
        except AssertionError as e:
            print(f"   ❌ FAILED: {str(e)}")
            failed += 1
        except Exception as e:
            print(f"   ❌ ERROR: {type(e).__name__}: {str(e)}")
            failed += 1

    print("\n" + "=" * 60)
    print(f"📊 Test Results: {passed} passed, {failed} failed")

    if failed == 0:
        print("🎉 All Phase 3 tests passed! Advanced AI scheduling integration is ready.")
        return True
    else:
        print("⚠️  Some tests failed. Please review the implementation.")
        return False


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
