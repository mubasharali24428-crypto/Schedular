"""A4 S8 verify — AI assistant API with advanced tool integration.

Tests that the assistant API correctly handles both Phase 1 and Phase 2 tools
in a unified endpoint.
"""

from __future__ import annotations

import json
import pytest
from django.test import RequestFactory
from django.http import JsonResponse

from ai.assistant_api import ai_assistant_tools, ai_assistant_status
from ai import advanced_scheduling as adv


@pytest.fixture
def factory():
    return RequestFactory()


@pytest.mark.django_db
def test_tools_list_includes_phase1_and_phase2(factory):
    """GET /ai/ returns both Phase 1 and Phase 2 tools."""
    request = factory.get("/ai/")
    response = ai_assistant_tools(request)
    assert response.status_code == 200

    data = json.loads(response.content)
    assert data["success"] is True

    phase1 = [t for t in data["tools"] if t["phase"] == 1]
    phase2 = [t for t in data["tools"] if t["phase"] == 2]

    assert len(phase1) == 5
    assert len(phase2) == 7
    assert data["total"] == 12


@pytest.mark.django_db
def test_tools_list_phase2_has_writes_timetable_false(factory):
    """All Phase 2 tools in the list must have writes_timetable: false."""
    request = factory.get("/ai/")
    response = ai_assistant_tools(request)

    data = json.loads(response.content)
    for tool in data["tools"]:
        if tool["phase"] == 2:
            assert tool["spec"]["writes_timetable"] is False, f"Tool {tool['name']} allows writes!"


@pytest.mark.django_db
def test_execute_phase1_tool(factory, monkeypatch):
    """POST to /ai/ executes Phase 1 tools."""
    from ai.tool_executor import execute_tool

    monkeypatch.setattr(execute_tool.__globals__["_executor"], "_call_ai_with_tools",
                        lambda prompt, name, args: {"content": "[]"})

    request = factory.post("/ai/", data=json.dumps({
        "tool": "list_rooms",
        "args": {},
    }), content_type="application/json")
    response = ai_assistant_tools(request)

    assert response.status_code == 200
    data = json.loads(response.content)
    assert data["phase"] == 1


@pytest.mark.django_db
def test_execute_phase2_tool(factory):
    """POST to /ai/ executes Phase 2 advanced tools."""
    request = factory.post("/ai/", data=json.dumps({
        "tool": "detect_scheduling_patterns",
        "args": {"scope": "room"},
    }), content_type="application/json")
    response = ai_assistant_tools(request)

    assert response.status_code == 200
    data = json.loads(response.content)
    assert data["success"] is True
    assert data["phase"] == 2
    assert "pattern_analysis" in data["result"] or "recommendations" in data["result"]


@pytest.mark.django_db
def test_execute_phase2_tool_invalid_args(factory):
    """POST to /ai/ with invalid advanced tool args returns error."""
    request = factory.post("/ai/", data=json.dumps({
        "tool": "resolve_conflicts",
        "args": {},
    }), content_type="application/json")
    response = ai_assistant_tools(request)

    assert response.status_code == 400
    data = json.loads(response.content)
    assert data["success"] is False
    assert "Missing" in data["error"] or "required" in data["error"].lower()


@pytest.mark.django_db
def test_status_includes_advanced_tools(factory):
    """GET /ai/status/ includes advanced tool info."""
    request = factory.get("/ai/status/")
    response = ai_assistant_status(request)

    assert response.status_code == 200
    data = json.loads(response.content)
    assert data["success"] is True
    assert "advanced_tools" in data["tools"]
    assert data["tools"]["advanced_tools"]["count"] == 7


@pytest.mark.django_db
def test_cache_is_cleared():
    """Cache can be cleared between test runs."""
    from ai import advanced_scheduling as adv

    adv.clear_cache()
    # Cache should be empty now
    assert len(adv._CACHE) == 0


@pytest.mark.django_db
def test_cache_returns_different_results_for_different_args():
    """Caching respects argument differences."""
    from ai import advanced_scheduling as adv

    adv.clear_cache()

    result1 = adv.execute_advanced_tool_by_name("detect_scheduling_patterns", {"scope": "room"})
    result2 = adv.execute_advanced_tool_by_name("detect_scheduling_patterns", {"scope": "teacher"})

    # Both should execute (different args = different cache keys)
    assert "from_cache" not in result1 or result1.get("from_cache") is not True
    assert "from_cache" not in result2 or result2.get("from_cache") is not True


@pytest.mark.django_db
def test_unknown_tool_falls_through(factory):
    """Unknown tool name falls through to Phase 1 executor."""
    request = factory.post("/ai/", data=json.dumps({
        "tool": "nonexistent_tool",
        "args": {},
    }), content_type="application/json")
    response = ai_assistant_tools(request)

    assert response.status_code in (200, 400)


@pytest.mark.django_db
def test_async_execution(factory):
    """POST to /ai/ with async=True queues a job and returns job_id."""
    request = factory.post("/ai/", data=json.dumps({
        "tool": "detect_scheduling_patterns",
        "args": {"scope": "room"},
        "async": True,
    }), content_type="application/json")
    response = ai_assistant_tools(request)

    assert response.status_code == 200
    data = json.loads(response.content)
    assert data["success"] is True
    assert data["async"] is True
    assert "job_id" in data


@pytest.mark.django_db
def test_async_status_endpoint(factory):
    """GET /ai/async/ returns job status."""
    from ai.assistant_api import ai_assistant_async_status
    from ai import advanced_scheduling as adv
    import uuid

    job_id = str(uuid.uuid4())[:8]
    adv.async_execute_tool("detect_scheduling_patterns", {"scope": "room"}, job_id)

    request = factory.get(f"/ai/async/?job_id={job_id}")
    response = ai_assistant_async_status(request)

    assert response.status_code == 200
    data = json.loads(response.content)
    assert data["success"] is True
    assert data["job"]["status"] == "queued"


@pytest.mark.django_db
def test_tool_result_caching():
    """Verify that advanced tool results are cached."""
    from ai import advanced_scheduling as adv

    # Clear cache first to ensure clean state
    adv.clear_cache()

    args = {"scope": "room"}
    result1 = adv.execute_advanced_tool_by_name("detect_scheduling_patterns", args)
    assert result1.get("from_cache") is not True

    result2 = adv.execute_advanced_tool_by_name("detect_scheduling_patterns", args)
    assert result2.get("from_cache") is True

    cleared = adv.clear_cache()
    assert cleared > 0

    result3 = adv.execute_advanced_tool_by_name("detect_scheduling_patterns", args)
    assert result3.get("from_cache") is not True


@pytest.mark.django_db
def test_status_includes_async_jobs(factory):
    """GET /ai/status/ includes async job count."""
    request = factory.get("/ai/status/")
    response = ai_assistant_status(request)

    data = json.loads(response.content)
    assert "async_jobs" in data
    assert "total" in data["async_jobs"]
    assert "active" in data["async_jobs"]
