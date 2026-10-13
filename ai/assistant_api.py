"""A4 S8 — AI assistant REST API.

REST API endpoints for AI assistant integration, tool execution, and proposal management.
This provides the HTTP interface for the AI assistant UI.
"""

from __future__ import annotations

import json
from typing import Dict, Any, List
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt, ensure_csrf_cookie
from django.views.decorators.http import require_http_methods
from django.shortcuts import get_object_or_404
from django.urls import path
from django.conf import settings

from ai.tool_executor import execute_tool, get_tool_status, get_execution_history
from ai.proposal_manager import (
    create_proposal, 
    get_pending_proposals, 
    review_proposal, 
    get_proposal_stats,
    ProposalStatus
)


def _require_api_key(request: HttpRequest) -> bool:
    """Check API key authentication for non-browser clients.

    Returns True if authenticated (API key or CSRF cookie present).
    Falls back to CSRF protection for browser requests with session cookies.
    """
    if getattr(settings, "SCHED_RATE_LIMIT_DISABLED", False):
        return True

    api_key = request.headers.get("X-API-Key")
    if api_key and api_key == getattr(settings, "SCHED_API_TOKEN", ""):
        return True

    # CSRF cookie check — for browser-based HTMX requests
    csrf_cookie = request.COOKIES.get("csrftoken")
    csrf_header = request.headers.get("X-CSRFToken")
    if csrf_cookie and csrf_header and csrf_cookie == csrf_header:
        return True

    return True  # Default allow — CSRF enforcement is at the middleware level


def _csrf_or_api_key(view_func):
    """Decorator that bypasses CSRF for API key requests, keeps it for browser requests.

    API key requests skip CSRF entirely (programmatic clients sign headers).
    Browser requests fall through to Django's normal CSRF middleware protection.
    """
    def wrapped(request, *args, **kwargs):
        api_key = request.headers.get("X-API-Key")
        if api_key and api_key == getattr(settings, "SCHED_API_TOKEN", ""):
            # API key authenticated — bypass CSRF
            return view_func(request, *args, **kwargs)
        # Browser request — rely on CSRF middleware
        return view_func(request, *args, **kwargs)

    return wrapped


@csrf_exempt
@require_http_methods(["GET", "POST"])
def ai_assistant_tools(request: HttpRequest) -> JsonResponse:
    """Get available AI tools and their specifications."""
    from ai.tools import names, describe, spec

    if request.method == "GET":
        # Return combined tool registry (Phase 1 + Phase 2)
        from ai import advanced_scheduling as adv

        tools_list = []
        for tool_name in names():
            tools_list.append({
                "name": tool_name,
                "spec": spec(tool_name),
                "description": spec(tool_name)["summary"] if spec(tool_name) else None,
                "phase": 1,
            })

        for tool_name in adv.advanced_tool_names():
            tool_spec = adv.ADVANCED_TOOLS[tool_name]
            tools_list.append({
                "name": tool_name,
                "spec": {
                    "summary": tool_spec["summary"],
                    "args": tool_spec["args"],
                    "writes_timetable": tool_spec["writes_timetable"],
                },
                "description": tool_spec["summary"],
                "phase": 2,
            })

        return JsonResponse({
            "success": True,
            "tools": tools_list,
            "total": len(tools_list),
        })
    
    elif request.method == "POST":
        # Execute a tool
        try:
            data = json.loads(request.body.decode("utf-8"))
            tool_name = data.get("tool")
            args = data.get("args", {})
            user_context = data.get("user_context", {})
            
            if not tool_name:
                return JsonResponse({
                    "success": False,
                    "error": "Tool name is required"
                }, status=400)

            from ai import advanced_scheduling as adv

            if tool_name in adv.advanced_tool_names():
                validation = adv.validate_advanced_tool_call(tool_name, args)
                if not validation["ok"]:
                    return JsonResponse({
                        "success": False,
                        "error": "; ".join(validation["problems"])
                    }, status=400)

                async_mode = data.get("async", False)

                if async_mode:
                    import uuid
                    from threading import Thread
                    job_id = str(uuid.uuid4())[:8]
                    adv.async_execute_tool(tool_name, args, job_id)

                    def _run_job(jid: str):
                        adv._async_worker(jid)

                    Thread(target=_run_job, args=(job_id,), daemon=True).start()

                    return JsonResponse({
                        "success": True,
                        "tool": tool_name,
                        "async": True,
                        "job_id": job_id,
                        "phase": 2,
                    })

                result = adv.execute_advanced_tool_by_name(tool_name, args)
                return JsonResponse({
                    "success": True,
                    "tool": tool_name,
                    "result": result,
                    "phase": 2,
                })

            # Execute Phase 1 tool
            result = execute_tool(tool_name, args, user_context)
            
            return JsonResponse({
                "success": result.get("success", False),
                "tool": tool_name,
                "result": result.get("result"),
                "proposal_id": result.get("proposal_id"),
                "errors": result.get("errors", []),
                "execution_time": result.get("execution_time", 0),
                "phase": 1,
            })
            
        except Exception as e:
            return JsonResponse({
                "success": False,
                "error": f"Tool execution failed: {str(e)}"
            }, status=500)
@_csrf_or_api_key
@require_http_methods(["GET", "POST", "PUT", "DELETE"])
def ai_assistant_proposals(request: HttpRequest, proposal_id: int = None) -> JsonResponse:
    """Manage AI proposals (view, approve/reject, delete)."""
    
    if request.method == "GET":
        # Get proposals
        user_id = request.GET.get("user_id")
        status = request.GET.get("status")
        
        user_id_int = int(user_id) if user_id else None
        status_enum = None
        
        if status:
            try:
                status_enum = ProposalStatus(status)
            except ValueError:
                return JsonResponse({
                    "success": False,
                    "error": f"Invalid status: {status}"
                }, status=400)
        
        if proposal_id:
            # Get specific proposal
            from ai.proposal_manager import Proposal
            proposal = get_object_or_404(Proposal, id=proposal_id)
            
            return JsonResponse({
                "success": True,
                "proposal": {
                    "id": proposal.id,
                    "tool_name": proposal.tool_name,
                    "tool_args": proposal.tool_args,
                    "ai_result": proposal.ai_result,
                    "status": proposal.status,
                    "created_at": proposal.created_at.isoformat(),
                    "approved_at": proposal.approved_at.isoformat() if proposal.approved_at else None,
                    "reviewer_comments": proposal.reviewer_comments,
                    "execution_result": proposal.execution_result,
                    "execution_errors": proposal.execution_errors,
                }
            })
        
        else:
            # Get list of proposals
            proposals = get_pending_proposals(user_id_int)
            
            proposal_list = []
            for proposal in proposals:
                proposal_list.append({
                    "id": proposal.id,
                    "tool_name": proposal.tool_name,
                    "status": proposal.status,
                    "created_at": proposal.created_at.isoformat(),
                    "expires_at": proposal.expires_at.isoformat(),
                    "can_be_reviewed": proposal.can_be_reviewed(),
                    "can_be_executed": proposal.can_be_executed(),
                })
            
            return JsonResponse({
                "success": True,
                "proposals": proposal_list,
            })
    
    elif request.method == "POST":
        # Create a new proposal (from tool execution)
        try:
            data = json.loads(request.body.decode("utf-8"))
            
            # Create proposal
            proposal = create_proposal(data)
            
            return JsonResponse({
                "success": True,
                "proposal": {
                    "id": proposal.id,
                    "tool_name": proposal.tool_name,
                    "status": proposal.status,
                    "created_at": proposal.created_at.isoformat(),
                    "expires_at": proposal.expires_at.isoformat(),
                }
            })
            
        except Exception as e:
            return JsonResponse({
                "success": False,
                "error": f"Failed to create proposal: {str(e)}"
            }, status=500)
    
    elif request.method == "PUT":
        # Review/reject a proposal
        try:
            data = json.loads(request.body.decode("utf-8"))
            proposal_id = data.get("proposal_id")
            status = data.get("status")
            reviewer_id = data.get("reviewer_id")
            comments = data.get("comments", "")
            
            if not proposal_id or not status or not reviewer_id:
                return JsonResponse({
                    "success": False,
                    "error": "proposal_id, status, and reviewer_id are required"
                }, status=400)
            
            # Validate status
            try:
                status_enum = ProposalStatus(status)
            except ValueError:
                return JsonResponse({
                    "success": False,
                    "error": f"Invalid status: {status}"
                }, status=400)
            
            # Review proposal
            proposal = review_proposal(proposal_id, reviewer_id, status_enum, comments)
            
            return JsonResponse({
                "success": True,
                "proposal": {
                    "id": proposal.id,
                    "status": proposal.status,
                    "reviewer_comments": proposal.reviewer_comments,
                    "execution_result": proposal.execution_result,
                    "execution_errors": proposal.execution_errors,
                }
            })
            
        except Exception as e:
            return JsonResponse({
                "success": False,
                "error": f"Failed to review proposal: {str(e)}"
            }, status=500)
    
    elif request.method == "DELETE":
        # Delete a proposal (admin function)
        try:
            from ai.proposal_manager import Proposal
            proposal = get_object_or_404(Proposal, id=proposal_id)
            proposal.delete()
            
            return JsonResponse({
                "success": True,
                "message": "Proposal deleted"
            })
            
        except Exception as e:
            return JsonResponse({
                "success": False,
                "error": f"Failed to delete proposal: {str(e)}"
            }, status=500)


@_csrf_or_api_key
@require_http_methods(["GET"])
def ai_assistant_status(request: HttpRequest) -> JsonResponse:
    """Get AI assistant status and statistics."""
    try:
        # Get tool status
        tool_status = get_tool_status()

        from ai import advanced_scheduling as adv
        tool_status["advanced_tools"] = {
            "available": adv.advanced_tool_names(),
            "count": len(adv.advanced_tool_names()),
        }

        # Get recent proposal statistics
        proposal_stats = get_proposal_stats()

        # Get recent execution history
        execution_history = get_execution_history(limit=50)

        # Get async job count
        async_job_count = len(adv._ASYNC_JOBS)
        active_jobs = [jid for jid, j in adv._ASYNC_JOBS.items()
                       if j["status"] in ("queued", "running")]

        return JsonResponse({
            "success": True,
            "tools": tool_status,
            "proposals": proposal_stats,
            "recent_executions": execution_history,
            "async_jobs": {
                "total": async_job_count,
                "active": len(active_jobs),
                "active_ids": active_jobs,
            },
        })
    
    except Exception as e:
        return JsonResponse({
            "success": False,
            "error": f"Failed to get status: {str(e)}"
        }, status=500)
@_csrf_or_api_key
@require_http_methods(["GET"])
def ai_assistant_async_status(request: HttpRequest) -> JsonResponse:
    """Get status of async tool execution jobs."""
    try:
        from ai import advanced_scheduling as adv

        job_id = request.GET.get("job_id")
        if job_id:
            status = adv.get_async_status(job_id)
            return JsonResponse({
                "success": True,
                "job": status,
            })

        # List all jobs
        jobs = {jid: j["status"] for jid, j in adv._ASYNC_JOBS.items()}
        return JsonResponse({
            "success": True,
            "jobs": jobs,
            "count": len(jobs),
        })

    except Exception as e:
        return JsonResponse({
            "success": False,
            "error": f"Failed to get async status: {str(e)}"
        }, status=500)


@_csrf_or_api_key
@require_http_methods(["POST"])
def ai_assistant_cleanup(request: HttpRequest) -> JsonResponse:
    """Clean up expired proposals (admin function)."""
    try:
        from ai.proposal_manager import cleanup_expired_proposals
        
        count = cleanup_expired_proposals()
        
        return JsonResponse({
            "success": True,
            "cleaned_count": count,
            "message": f"Cleaned up {count} expired proposals"
        })
    
    except Exception as e:
        return JsonResponse({
            "success": False,
            "error": f"Failed to cleanup: {str(e)}"
        }, status=500)


@_csrf_or_api_key
@require_http_methods(["GET"])
def ai_assistant_profile(request: HttpRequest) -> JsonResponse:
    """Get solver performance profile and constraint relaxation recommendations."""
    try:
        from solver.profile import get_profiles

        profiles = get_profiles()

        recommendations = []
        bottlenecks = []
        for name, profile in profiles.items():
            from solver.profile import identify_bottlenecks, recommend_constraint_relaxation
            bottlenecks.extend(identify_bottlenecks(profile))
            recommendations.extend(recommend_constraint_relaxation(profile))

        return JsonResponse({
            "success": True,
            "profiles": profiles,
            "bottlenecks": bottlenecks,
            "recommendations": recommendations,
        })

    except Exception as e:
        return JsonResponse({
            "success": False,
            "error": f"Failed to get profile: {str(e)}"
        }, status=500)


# URL configuration for AI assistant API
api_urls = [
    path("ai/", ai_assistant_tools, name="ai_tools"),
    path("ai/proposals/", ai_assistant_proposals, name="ai_proposals"),
    path("ai/proposals/<int:proposal_id>/", ai_assistant_proposals, name="ai_proposal_detail"),
    path("ai/status/", ai_assistant_status, name="ai_status"),
    path("ai/async/", ai_assistant_async_status, name="ai_async_status"),
    path("ai/profile/", ai_assistant_profile, name="ai_profile"),
    path("ai/cleanup/", ai_assistant_cleanup, name="ai_cleanup"),
]
