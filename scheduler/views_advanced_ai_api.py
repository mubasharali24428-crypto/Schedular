"""A4 S9 — Advanced AI scheduling API endpoints (Phase 2 Enhancement).

REST API for advanced AI scheduling tools: conflict resolution,
optimization, and semester-wide planning.
"""

from __future__ import annotations

import json
from typing import Any, Dict
from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from ai import advanced_scheduling as adv


@csrf_exempt
@require_http_methods(["GET"])
def list_advanced_tools(request: HttpRequest) -> JsonResponse:
    """Get list of available advanced tools and their specifications."""
    tools_spec = adv.advanced_tools_spec
    
    return JsonResponse({
        "success": True,
        "tools": tools_spec.get("tools", {}),
        "names": tools_spec.get("names", []),
        "descriptions": tools_spec.get("descriptions", []),
    })


@csrf_exempt
@require_http_methods(["POST"])
def execute_advanced_tool(request: HttpRequest) -> JsonResponse:
    """Execute an advanced AI scheduling tool."""
    try:
        data = json.loads(request.body.decode("utf-8"))
        tool_name = data.get("tool_name")
        args = data.get("args", {})
        user_context = data.get("user_context", {})
        
        if not tool_name:
            return JsonResponse({
                "success": False,
                "error": "Tool name is required"
            }, status=400)
        
        # Validate tool call
        validation = adv.validate_advanced_tool_call(tool_name, args)
        if not validation["ok"]:
            return JsonResponse({
                "success": False,
                "error": "; ".join(validation["problems"])
            }, status=400)
        
        # Execute the tool via centralized dispatcher with timing
        import time
        exec_start = time.time()
        result = adv.execute_advanced_tool_by_name(tool_name, args)
        result["execution_time"] = time.time() - exec_start
        
        return JsonResponse({
            "success": True,
            "tool": tool_name,
            "result": result,
            "execution_time": result.get("execution_time", 0),
        })
        
    except Exception as e:
        return JsonResponse({
            "success": False,
            "error": f"Tool execution failed: {str(e)}"
        }, status=500)


# URL configuration for advanced AI API
from django.urls import path

advanced_ai_api_urls = [
    path("tools/list/", list_advanced_tools, name="list_advanced_tools"),
    path("tools/execute/", execute_advanced_tool, name="execute_advanced_tool"),
]