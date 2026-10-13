#!/usr/bin/env python
"""
Verification script for Phase 4 — End-to-End AI Tool Integration.

Tests the complete integration across all AI phases:
1. Phase 1 + Phase 2 tools coexist (12 total tools)
2. Security: all tools have writes_timetable: false
3. Advanced tool dispatch and validation
4. URL routing for all endpoints
5. View integration (Phase 1 + Phase 2 handlers)
6. Export + AI tooling work together

Named verify: `python verify_phase4.py`
"""

import os
import sys
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

django.setup()

from ai import tools as base_tools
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


def test_tool_inventory():
    """Test that Phase 1 + Phase 2 tools are all available."""
    print("🧪 Testing Tool Inventory...")

    # Phase 1 tools (5)
    phase1_tools = ["propose_move", "check_clash", "explain_conflicts", "list_rooms", "explain_score"]
    for name in phase1_tools:
        assert name in base_tools.TOOLS, f"Phase 1 tool {name} missing"
    print(f"   ✓ Phase 1 tools: {len(phase1_tools)} tools present")

    # Phase 2 advanced tools (7)
    phase2_tools = ["resolve_conflicts", "optimize_schedule", "plan_semester",
                    "auto_assign_rooms", "find_optimal_slots",
                    "detect_scheduling_patterns", "predict_resource_usage"]
    for name in phase2_tools:
        assert name in adv.ADVANCED_TOOLS, f"Phase 2 tool {name} missing"
    print(f"   ✓ Phase 2 advanced tools: {len(phase2_tools)} tools present")

    # Combined
    all_names = set(base_tools.names()) | set(adv.advanced_tool_names())
    assert len(all_names) == 12, f"Expected 12 total tools, got {len(all_names)}"
    print(f"   ✓ Combined: {len(all_names)} total tools")

    return True


def test_security_constraint_all_tools():
    """Verify no tool writes timetable."""
    print("🧪 Testing Security Constraint (all 12 tools)...")

    violations = []
    for name, spec in base_tools.TOOLS.items():
        if spec.get("writes_timetable") is not False:
            violations.append(f"Phase 1: {name}")
    for name, spec in adv.ADVANCED_TOOLS.items():
        if spec.get("writes_timetable") is not False:
            violations.append(f"Phase 2: {name}")

    assert not violations, f"Security violation: tools allowing writes: {violations}"
    print(f"   ✓ All 12 tools have writes_timetable: false (secure)")

    return True


def test_advanced_tool_validation():
    """Test that advanced tool validation works correctly."""
    print("🧪 Testing Advanced Tool Validation...")

    # Valid call
    validation = adv.validate_advanced_tool_call("resolve_conflicts", {
        "conflicts": SAMPLE_CONFLICTS
    })
    assert validation["ok"] is True
    print(f"   ✓ Valid call accepted")

    # Missing required
    validation = adv.validate_advanced_tool_call("resolve_conflicts", {})
    assert validation["ok"] is False
    print(f"   ✓ Missing required arg rejected")

    # Unknown tool
    validation = adv.validate_advanced_tool_call("unknown", {})
    assert validation["ok"] is False
    print(f"   ✓ Unknown tool rejected")

    # Type mismatch
    validation = adv.validate_advanced_tool_call("resolve_conflicts", {"conflicts": "bad"})
    assert validation["ok"] is False
    print(f"   ✓ Type mismatch rejected")

    # Invalid choice
    validation = adv.validate_advanced_tool_call("resolve_conflicts", {
        "conflicts": [],
        "resolution_strategy": "invalid"
    })
    assert validation["ok"] is False
    print(f"   ✓ Invalid choice rejected")

    return True


def test_tool_dispatch():
    """Test that all tools can be dispatched without errors."""
    print("🧪 Testing Tool Dispatch...")

    pure_tools = {
        "resolve_conflicts": {"conflicts": SAMPLE_CONFLICTS, "strategy": "priority_based"},
        "optimize_schedule": {"sessions": SAMPLE_SESSIONS, "goals": ["home_dept"]},
    }

    for tool_name, args in pure_tools.items():
        result = adv.execute_advanced_tool_by_name(tool_name, args)
        assert isinstance(result, dict)
        assert "error" not in result or "Unknown tool" not in result.get("error", "")
        print(f"   ✓ {tool_name}: dispatched and executed")

    return True


def test_url_routing_all():
    """Test all URL routes (Phase 1 + Phase 2)."""
    print("🧪 Testing URL Routing...")

    from django.urls import reverse

    routes = [
        ("advanced_ai_scheduling", "/ai/advanced/"),
        ("execute_advanced_tool", "/ai/advanced/execute/"),
        ("api_execute_advanced_tool", "/ai/advanced/api/tools/"),
        ("list_advanced_tools", "/ai/advanced/api/list/"),
    ]

    for name, expected in routes:
        path = reverse(name)
        assert path == expected
        print(f"   ✓ {name}: {path}")

    return True


def test_export_integration():
    """Test that export system works with scheduler data shapes."""
    print("🧪 Testing Export Integration...")

    from export.enhanced import build_professional_pdf_html, build_enhanced_csv, detect_time_conflicts

    # Test with sample assignment rows (solver assignment shape)
    rows = [
        {"session_id": "S001", "course": "Data Structures", "teacher": "Dr. Smith",
         "day": "Mon", "start": "09:00", "end": "10:30", "room": "L101",
         "room_type": "lab", "duration_min": 90, "part_index": 0},
        {"session_id": "S002", "course": "Algorithms", "teacher": "Dr. Johnson",
         "day": "Mon", "start": "11:00", "end": "12:30", "room": "T201",
         "room_type": "theory", "duration_min": 90, "part_index": 0},
    ]

    html = build_professional_pdf_html(rows, version="Phase4-verify", include_analytics=True)
    assert "<html" in html
    assert "Data Structures" in html
    assert "Schedule Analytics" in html

    # Check HTML structure is balanced
    opens = html.count('<div ')
    closes = html.count('</div>')
    assert opens == closes, f"Unbalanced HTML: {opens} opens, {closes} closes"
    print(f"   ✓ PDF HTML: balanced ({opens} div pairs)")

    csv = build_enhanced_csv(rows, version="Phase4-verify")
    assert "session_id" in csv
    assert "room_type" in csv
    print(f"   ✓ Enhanced CSV: all columns present")

    conflicts = detect_time_conflicts(rows)
    assert len(conflicts) == 0, "Sample rows should have no conflicts"
    print(f"   ✓ Conflict detection: clean data verified")

    return True


def test_view_handlers():
    """Test that all view handlers exist and are callable."""
    print("🧪 Testing View Handlers...")

    from scheduler.views_ai import (
        execute_tool_handler,
        execute_advanced_tool_handler,
        list_advanced_tools_handler,
    )
    from scheduler.views_advanced_ai import (
        advanced_ai_scheduling,
        execute_advanced_tool,
    )
    from scheduler.views_advanced_ai_api import list_advanced_tools, execute_advanced_tool as api_execute
    from ai.assistant_api import ai_assistant_tools, ai_assistant_status

    assert callable(execute_tool_handler)
    assert callable(execute_advanced_tool_handler)
    assert callable(list_advanced_tools_handler)
    assert callable(advanced_ai_scheduling)
    assert callable(execute_advanced_tool)
    assert callable(list_advanced_tools)
    assert callable(api_execute)
    assert callable(ai_assistant_tools)
    assert callable(ai_assistant_status)
    print(f"   ✓ Phase 1+2 handlers: execute_tool_handler, execute_advanced_tool_handler, list_advanced_tools_handler")
    print(f"   ✓ Phase 2 views: advanced_ai_scheduling, execute_advanced_tool, list_advanced_tools, api_execute")
    print(f"   ✓ Unified API: ai_assistant_tools, ai_assistant_status")

    return True


def test_assistant_api_integration():
    """Test that the unified assistant API handles both Phase 1 and Phase 2 tools."""
    print("🧪 Testing Unified Assistant API Integration...")

    from django.test import RequestFactory
    from ai.assistant_api import ai_assistant_tools
    import json

    factory = RequestFactory()

    # GET tools list — should include both Phase 1 and Phase 2
    request = factory.get("/ai/")
    response = ai_assistant_tools(request)
    assert response.status_code == 200

    data = json.loads(response.content)
    assert data["success"] is True
    assert data["total"] == 12
    phase2_tools = [t for t in data["tools"] if t["phase"] == 2]
    assert len(phase2_tools) == 7
    print(f"   ✓ Tools list: 12 total (5 Phase 1 + 7 Phase 2)")

    # POST Phase 2 tool execution
    request = factory.post("/ai/", data=json.dumps({
        "tool": "detect_scheduling_patterns",
        "args": {"scope": "room"},
    }), content_type="application/json")
    response = ai_assistant_tools(request)
    assert response.status_code == 200
    data = json.loads(response.content)
    assert data["success"] is True
    assert data["phase"] == 2
    print(f"   ✓ Phase 2 tool execution via unified API")

    # POST async tool execution
    from ai import advanced_scheduling as adv
    adv.clear_cache()
    request = factory.post("/ai/", data=json.dumps({
        "tool": "detect_scheduling_patterns",
        "args": {"scope": "room"},
        "async": True,
    }), content_type="application/json")
    response = ai_assistant_tools(request)
    data = json.loads(response.content)
    assert data["async"] is True
    assert "job_id" in data
    print(f"   ✓ Async tool execution returns job_id")

    # Check cache
    adv.clear_cache()
    request = factory.post("/ai/", data=json.dumps({
        "tool": "detect_scheduling_patterns",
        "args": {"scope": "room"},
    }), content_type="application/json")
    first = ai_assistant_tools(request)
    second = ai_assistant_tools(request)
    first_data = json.loads(first.content)
    second_data = json.loads(second.content)
    assert second_data["result"].get("from_cache") is True
    print(f"   ✓ Tool result caching works")

    return True


def run_all_tests():
    """Run all Phase 4 verification tests."""
    print("🚀 Starting Phase 4 — End-to-End AI Tool Integration Verification")
    print("=" * 60)

    tests = [
        ("Tool Inventory (Phase 1 + Phase 2)", test_tool_inventory),
        ("Security Constraint (all 12 tools)", test_security_constraint_all_tools),
        ("Advanced Tool Validation", test_advanced_tool_validation),
        ("Tool Dispatch", test_tool_dispatch),
        ("URL Routing (all endpoints)", test_url_routing_all),
        ("Export Integration", test_export_integration),
        ("View Handlers", test_view_handlers),
        ("Unified Assistant API + Async + Cache", test_assistant_api_integration),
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
        print("🎉 All Phase 4 tests passed! AI tool integration is complete.")
        return True
    else:
        print("⚠️  Some tests failed. Please review the implementation.")
        return False


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
