"""A4 S9 — Advanced AI scheduling views (Phase 2 Enhancement).

Views for the advanced AI scheduling interface: conflict resolution,
optimization, and semester-wide planning.
"""

from __future__ import annotations

import json
from typing import Dict
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods
from ai.errors import server_error
from scheduler import services
from scheduler.ai_scope import scope_advanced_call
from scheduler.security import (  # P1.7: AI mutations are write-role only
    WRITE_ROLES,
    ai_tool_rate_limited,
    require_write_role,
    role_of,
)

from ai import advanced_scheduling as adv
from scheduler.views_ui import list_filter_options


@login_required
def advanced_ai_scheduling(request: HttpRequest) -> HttpResponse:
    """Main advanced AI scheduling interface."""
    # Get available advanced tools
    tools = adv.advanced_tools_spec

    # Get execution context from request
    context = {
        "tools": tools.get("tools", {}),
        "tool_names": tools.get("names", []),
        "tool_descriptions": tools.get("descriptions", []),
        "page_title": "Advanced AI Scheduling",
        # The pickers must offer the semesters/departments that exist, not a
        # 2024-vintage hardcoded list (see views_ui.list_filter_options).
        **list_filter_options(request.user),
        "can_write": role_of(request.user) in WRITE_ROLES,
    }

    return render(request, "advanced_ai_scheduling.html", context)


@require_http_methods(["POST"])
@login_required
@require_write_role
@ai_tool_rate_limited
def execute_advanced_tool(request: HttpRequest) -> JsonResponse:
    """Execute an advanced AI scheduling tool.

    P1.7 (audit): this route is mounted directly in config/urls.py outside the
    /api/ lane, so the token scope gate never sees it — login + WRITE_ROLES are
    the only things in front of a scheduling mutation, and they must both hold.
    1.6: per-user throttled too (paid provider calls behind the role gate)."""
    try:
        data = json.loads(request.body.decode("utf-8"))
        tool_name = data.get("tool_name")
        args = data.get("args", {})

        if not tool_name:
            return JsonResponse({
                "success": False,
                "error": "Tool name is required"
            }, status=400)

        # Server-owned scope: the department selectors in the UI are a
        # convenience, not an authorization boundary.
        try:
            args = scope_advanced_call(request.user, tool_name, args)
        except services.DomainError as exc:
            return JsonResponse({
                "success": False,
                "error": "; ".join(exc.errors),
            }, status=403)

        # Validate tool call
        validation = adv.validate_advanced_tool_call(tool_name, args)
        if not validation["ok"]:
            return JsonResponse({
                "success": False,
                "error": "; ".join(validation["problems"])
            }, status=400)

        # Execute the tool via the centralized dispatcher
        result = adv.execute_advanced_tool_by_name(tool_name, args)

        return JsonResponse({
            "success": True,
            "tool": tool_name,
            "result": result,
            "execution_time": result.get("execution_time", 0),
        })

    except Exception:
        return server_error("Tool execution failed")


def execute_advanced_tool_by_name(tool_name: str, args: Dict) -> Dict:
    """Delegate to the centralized implementation in advanced_scheduling."""
    import time
    execution_start = time.time()
    result = adv.execute_advanced_tool_by_name(tool_name, args)
    execution_time = time.time() - execution_start
    result["execution_time"] = execution_time
    return result
