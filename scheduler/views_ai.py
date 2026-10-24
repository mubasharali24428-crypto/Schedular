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
    review_proposal,
    ProposalStatus
)
from scheduler.models import LLMCredential
from scheduler.services import decrypt_llm_key
from ai.providers import complete, ProviderConfig
from ai.prompts import system_prompt as get_system_prompt
from django.contrib.auth.decorators import login_required
from django.urls import path
from ai.errors import server_error
from scheduler.security import require_write_role  # P1.7: AI mutations are write-role only


@login_required
@require_POST
@require_write_role
def ai_assistant(request: HttpRequest) -> HttpResponse:
    """AI tool execution endpoint (the assistant page was removed, F-23).

    P1.7: gated on WRITE_ROLES in the view itself — `login_required` only
    proves identity, and every action under `handle_tool_execution` (tool
    execution, advanced tools, proposal review) is a scheduling mutation the
    locked domain rule reserves for Admin/HR (HODs included)."""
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
        # Execute the tool
        result = execute_tool(
            tool_name=tool_name,
            args=tool_args,
            user_context={
                "user_id": request.user.id,
                "username": request.user.username,
                "department": getattr(request.user, 'department', 'Unknown'),
                "semester": getattr(request.user, 'semester', 'Fall 2024'),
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
    """Review and approve/reject an AI proposal."""
    proposal_id = data.get("proposal_id")
    action = data.get("action")  # "approve" or "reject"
    comments = data.get("comments", "")
    
    if not proposal_id or not action:
        return JsonResponse({
            "success": False,
            "error": "proposal_id and action are required"
        }, status=400)
    
    try:
        if action == "approve":
            new_status = ProposalStatus.APPROVED
        elif action == "reject":
            new_status = ProposalStatus.REJECTED
        else:
            return JsonResponse({
                "success": False,
                "error": f"Invalid action: {action}"
            }, status=400)
        
        proposal = review_proposal(
            proposal_id=proposal_id,
            reviewer_id=request.user.id,
            status=new_status,
            comments=comments
        )
        
        return JsonResponse({
            "success": True,
            "message": f"Proposal {proposal_id} {action}d successfully",
            "proposal": {
                "id": proposal.id,
                "status": proposal.status,
                "execution_result": proposal.execution_result,
                "execution_errors": proposal.execution_errors,
            }
        })
        
    except Exception:
        return server_error("Failed to review proposal")
def chat_handler(request: HttpRequest, data: Dict) -> JsonResponse:
    """Handle AI chat requests."""
    question = data.get("question", "")
    
    if not question:
        return JsonResponse({
            "success": False,
            "error": "Question is required"
        }, status=400)
    
    try:
        # Get default LLM key
        cred = LLMCredential.objects.filter(
            user=request.user,
            is_default=True
        ).first() or LLMCredential.objects.filter(
            user=request.user
        ).first()
        
        if not cred:
            return JsonResponse({
                "success": False,
                "error": "No LLM key configured. Please add an AI key first."
            }, status=400)
        
        # Decrypt key
        key = decrypt_llm_key(cred)
        
        # Get system prompt
        system_prompt = get_system_prompt()
        
        # Call AI
        response = complete(
            ProviderConfig(
                provider=cred.provider,
                model=cred.model,
                api_key=key,
                base_url=cred.base_url,
            ),
            system_prompt,
            question[:200_000],  # Limit question length
            reasoning=bool(data.get("reasoning")),
        )
        
        return JsonResponse({
            "success": True,
            "response": response,
        })
        
    except Exception:
        return server_error("Chat response failed")
# URL patterns for AI assistant views

ai_assistant_patterns = [
    path("ai/", ai_assistant, name="ai_assistant"),
]