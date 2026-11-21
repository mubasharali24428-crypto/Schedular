"""A4 S9 — AI assistant views and API integration.

Integrates AI tool execution with the Django REST framework and UI.
This connects the AI assistant to the existing scheduling system.
"""

from __future__ import annotations

import json
from typing import Dict
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.http import require_POST

from ai.tool_executor import execute_tool
from ai.proposal_manager import (
    Proposal,
    review_proposal,
    ProposalStatus
)
from scheduler import services as domain_services
from scheduler.ai_scope import ensure_visible_sessions, scope_advanced_call
from ai.providers import complete
from django.contrib.auth.decorators import login_required
from django.urls import path
from ai.errors import server_error
from scheduler.security import ai_tool_rate_limited, require_write_role  # P1.7: AI mutations are write-role only


@login_required
@require_POST
@require_write_role
@ai_tool_rate_limited
def ai_assistant(request: HttpRequest) -> HttpResponse:
    """AI tool execution endpoint (the assistant page was removed, F-23).

    P1.7: gated on WRITE_ROLES in the view itself — `login_required` only
    proves identity, and every action under `handle_tool_execution` (tool
    execution, advanced tools, proposal review) is a scheduling mutation the
    locked domain rule reserves for Admin/HR (HODs included). 1.6: also
    per-user throttled — this endpoint fronts paid provider calls, and the
    throttle sits inside the role gate so refusals are free."""
    return handle_tool_execution(request)


def handle_tool_execution(request: HttpRequest) -> HttpResponse:
    """Handle AI tool execution requests."""
    try:
        data = json.loads(request.body.decode("utf-8"))
        action = data.get("action")
        
        if action == "execute_tool":
            return execute_tool_handler(request, data)
        elif action == "execute_advanced_tool":
            return execute_advanced_tool_handler(request, data)
        elif action == "review_proposal":
            return review_proposal_handler(request, data)
        elif action == "list_advanced_tools":
            return list_advanced_tools_handler()
        elif action == "chat_with_ai":
            return chat_handler(request, data)
        else:
            return JsonResponse({
                "success": False,
                "error": f"Unknown action: {action}"
            }, status=400)
            
    except Exception:
        return server_error("Request processing failed")
def execute_tool_handler(request: HttpRequest, data: Dict) -> JsonResponse:
    """Execute an AI tool and create proposal."""
    tool_name = data.get("tool_name")
    tool_args = data.get("tool_args", {})
    
    if not tool_name:
        return JsonResponse({
            "success": False,
            "error": "Tool name is required"
        }, status=400)
    
    try:
        # Scope check before any provider call: a HOD may not reason about
        # another department's session ids through this legacy endpoint.
        try:
            ensure_visible_sessions(request.user, tool_args)
        except domain_services.DomainError as exc:
            return JsonResponse({"success": False, "error": "; ".join(exc.errors)},
                                status=403)

        # Real caller context: the profile's department and an explicit or
        # published semester. Never manufactures "Unknown"/"Fall 2024".
        from scheduler.models_version import AppUser, TimetableVersion
        from scheduler.security import role_of

        semester = (data.get("semester") or "").strip()
        if not semester:
            scope = domain_services.department_scope(request.user)
            versions = TimetableVersion.objects.filter(state="published")
            if scope is not None:
                versions = versions.filter(department=scope) if scope else versions.none()
            latest = versions.order_by("-id").first()
            semester = latest.semester if latest else ""

        # Execute the tool
        result = execute_tool(
            tool_name=tool_name,
            args=tool_args,
            user_context={
                "user_id": request.user.id,
                "username": request.user.username,
                "role": role_of(request.user),
                "department": AppUser.department_of(request.user),
                "semester": semester,
            }
        )
        
        if result.get("success"):
            return JsonResponse({
                "success": True,
                "message": f"Tool '{tool_name}' executed successfully",
                "proposal_id": result.get("proposal_id"),
                "execution_time": result.get("execution_time", 0),
            })
        else:
            return JsonResponse({
                "success": False,
                "error": f"Tool execution failed: {result.get('errors', ['Unknown error'])[0]}"
            }, status=400)
            
    except Exception:
        return server_error("Tool execution error")


def execute_advanced_tool_handler(request: HttpRequest, data: Dict) -> JsonResponse:
    """Execute an advanced AI scheduling tool."""
    tool_name = data.get("tool_name")
    tool_args = data.get("args", {})

    if not tool_name:
        return JsonResponse({
            "success": False,
            "error": "Tool name is required"
        }, status=400)

    try:
        from ai import advanced_scheduling as adv

        try:
            tool_args = scope_advanced_call(request.user, tool_name, tool_args)
        except domain_services.DomainError as exc:
            return JsonResponse({"success": False, "error": "; ".join(exc.errors)},
                                status=403)

        validation = adv.validate_advanced_tool_call(tool_name, tool_args)
        if not validation["ok"]:
            return JsonResponse({
                "success": False,
                "error": "; ".join(validation["problems"])
            }, status=400)

        result = adv.execute_advanced_tool_by_name(tool_name, tool_args)

        return JsonResponse({
            "success": True,
            "tool": tool_name,
            "result": result,
            "execution_time": result.get("execution_time", 0),
        })

    except Exception:
        return server_error("Advanced tool execution error")


def list_advanced_tools_handler() -> JsonResponse:
    """List available advanced AI tools."""
    from ai import advanced_scheduling as adv
    spec = adv.advanced_tools_spec
    return JsonResponse({
        "success": True,
        "tools": spec.get("tools", {}),
        "names": spec.get("names", []),
        "descriptions": spec.get("descriptions", []),
    })


def review_proposal_handler(request: HttpRequest, data: Dict) -> JsonResponse:
    """Review and approve/reject an AI proposal.

    The decision lives in its own ``decision`` field. The old handler read the
    same ``action`` field the dispatcher matches on, which made this branch
    impossible to reach: the dispatcher only selected it for
    ``action == "review_proposal"`` and the handler then rejected that value.
    """
    proposal_id = data.get("proposal_id")
    decision = (data.get("decision") or "").strip()
    comments = data.get("comments", "")

    if not proposal_id or not decision:
        return JsonResponse({
            "success": False,
            "error": "proposal_id and decision are required"
        }, status=400)

    if decision not in ("approve", "reject"):
        return JsonResponse({
            "success": False,
            "error": f"Invalid decision: {decision}; expected approve or reject"
        }, status=400)

    try:
        proposal = Proposal.objects.filter(pk=proposal_id).first()
    except (TypeError, ValueError):
        return JsonResponse({"success": False, "error": "Invalid proposal_id"}, status=400)
    if proposal is None:
        return JsonResponse({"success": False, "error": "Proposal not found"}, status=404)
    # Ownership: a proposal records what its requester asked the model to do.
    # Another writer may not approve it on their behalf; only a superuser may.
    if proposal.user_id != request.user.id and not request.user.is_superuser:
        return JsonResponse({
            "success": False,
            "error": "You can only review your own proposals"
        }, status=403)

    try:
        new_status = (ProposalStatus.APPROVED if decision == "approve"
                      else ProposalStatus.REJECTED)
        proposal = review_proposal(
            proposal_id=proposal_id,
            reviewer_id=request.user.id,
            status=new_status,
            comments=comments
        )
    except ValueError as exc:
        return JsonResponse({"success": False, "error": str(exc)}, status=400)
    except Exception:
        return server_error("Failed to review proposal")

    return JsonResponse({
        "success": True,
        "message": f"Proposal {proposal_id} {decision}d successfully",
        "proposal": {
            "id": proposal.id,
            "status": proposal.status,
            "execution_result": proposal.execution_result,
            "execution_errors": proposal.execution_errors,
        }
    })
def chat_handler(request: HttpRequest, data: Dict) -> JsonResponse:
    """Deprecated JSON chat action, kept for existing callers.

    It now runs through `scheduler.chat_service` so the cooldown, daily budget,
    question limit, credential ownership and advisory prompt match the assistant
    workspace. The response is unchanged; the successor is the streaming UI at
    `/assistant/`, advertised by the `Deprecation`/`Link` headers.
    """
    from scheduler import chat_service

    try:
        question = chat_service.validate_question(data.get("question", ""))
        credential = chat_service.resolve_credential(request.user, data.get("credential"))
        chat_service.claim_send(request.user)
        chat_service.acquire_busy(request.user)
        try:
            _, answer = chat_service.ask(
                request.user, question, credential,
                reasoning=bool(data.get("reasoning")),
                complete_fn=complete, persist=False,
            )
        finally:
            chat_service.release_busy(request.user)
    except chat_service.ChatError as exc:
        return JsonResponse(
            {"success": False, "error": str(exc)}, status=400,
            headers=_deprecation_headers())
    except Exception:
        return server_error("Chat response failed")

    return JsonResponse(
        {"success": True, "response": answer}, headers=_deprecation_headers())


def _deprecation_headers() -> Dict[str, str]:
    return {
        "Deprecation": "true",
        "Link": '</assistant/>; rel="successor-version"',
    }
# URL patterns for AI assistant views

ai_assistant_patterns = [
    path("ai/", ai_assistant, name="ai_assistant"),
]