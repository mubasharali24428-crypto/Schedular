"""A4 S7 — AI proposal management system.

Manages AI tool execution proposals, their lifecycle, and integration with the scheduler.
This is the workflow layer that connects AI outputs to user review and execution.
"""

from __future__ import annotations

import json
import time
from enum import Enum
from typing import Any, Dict, List, Optional
from datetime import datetime

from django.db import models
from django.utils import timezone

from ai.tools import TOOLS


class ProposalStatus(str, Enum):
    """Status states for AI proposals."""
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTING = "executing"
    COMPLETED = "completed"
    EXPIRED = "expired"
class Proposal(models.Model):
    """AI tool execution proposal."""
    
    # Tool execution details
    tool_name = models.CharField(max_length=100)
    tool_args = models.JSONField()
    
    # AI execution results
    ai_result = models.JSONField()
    execution_time = models.FloatField()
    
    # Status and workflow
    status = models.CharField(
        max_length=20,
        choices=[(s.value, s.name.replace("_", " ").title()) for s in ProposalStatus],
        default=ProposalStatus.PENDING_REVIEW.value
    )
    
    # User context
    user_id = models.IntegerField()  # Django user ID
    user_context = models.JSONField(default=dict)
    
    # Approval workflow
    reviewer_id = models.IntegerField(null=True, blank=True)
    reviewer_comments = models.TextField(blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    
    # Execution results
    execution_result = models.JSONField(null=True, blank=True)
    execution_errors = models.JSONField(null=True, blank=True)
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    expires_at = models.DateTimeField()
    
    class Meta:
        app_label = 'scheduler'
        indexes = [
            models.Index(fields=["status", "created_at"]),
            models.Index(fields=["user_id", "created_at"]),
            models.Index(fields=["tool_name"]),
        ]
        ordering = ["-created_at"]
    
    def __str__(self):
        return f"{self.tool_name} proposal by User {self.user_id} - {self.status}"
    
    def can_be_reviewed(self) -> bool:
        """Check if proposal can be reviewed."""
        return self.status == ProposalStatus.PENDING_REVIEW
    
    def can_be_executed(self) -> bool:
        """Check if proposal can be executed."""
        return self.status == ProposalStatus.APPROVED
    
    def is_expired(self) -> bool:
        """Check if proposal has expired."""
        return timezone.now() > self.expires_at
class ProposalManager:
    """Manages proposal lifecycle and operations."""
    
    @staticmethod
    def create(proposal_data: Dict) -> Proposal:
        """Create a new proposal from AI tool execution."""
        # Import here to avoid circular import
        from ai.tool_executor import execute_tool
        
        # Calculate expiration (24 hours from creation)
        expires_at = timezone.now() + timezone.timedelta(hours=24)
        
        proposal = Proposal.objects.create(
            tool_name=proposal_data["tool_name"],
            tool_args=proposal_data["args"],
            ai_result=proposal_data["result"],
            execution_time=proposal_data.get("execution_time", 0),
            user_id=proposal_data.get("user_context", {}).get("user_id", 1),
            user_context=proposal_data.get("user_context", {}),
            expires_at=expires_at,
        )
        
        return proposal
    
    @staticmethod
    def review(proposal_id: int, reviewer_id: int, status: ProposalStatus, comments: str = "") -> Proposal:
        """Review a proposal (approve or reject)."""
        proposal = Proposal.objects.get(id=proposal_id)
        
        if not proposal.can_be_reviewed():
            raise ValueError(f"Proposal {proposal_id} cannot be reviewed (status: {proposal.status})")
        
        proposal.reviewer_id = reviewer_id
        proposal.status = status.value
        proposal.reviewer_comments = comments
        
        if status == ProposalStatus.APPROVED:
            proposal.approved_at = timezone.now()
        
        proposal.save()
        
        if status == ProposalStatus.APPROVED:
            # Start execution process
            ProposalManager._start_execution(proposal)
        
        return proposal
    
    @staticmethod
    def _start_execution(proposal: Proposal) -> None:
        """Start executing an approved proposal."""
        proposal.status = ProposalStatus.EXECUTING.value
        proposal.save()
        
        # Schedule execution (could be async in real implementation)
        try:
            execution_result = ProposalManager._execute_proposal_tool(proposal)
            proposal.status = ProposalStatus.COMPLETED.value
            proposal.execution_result = execution_result
        except Exception as e:
            proposal.status = ProposalStatus.REJECTED.value
            proposal.execution_errors = [str(e)]
        
        proposal.save()
    
    @staticmethod
    def _execute_proposal_tool(proposal: Proposal) -> Dict:
        """Execute the tool associated with a proposal."""
        # This would integrate with the reschedule API
        # For now, return a mock result
        
        tool_spec = TOOLS.get(proposal.tool_name)
        if not tool_spec:
            raise ValueError(f"Unknown tool: {proposal.tool_name}")
        
        # For now, return the AI result
        # In production, this would actually execute the tool
        # and update the scheduler's state
        return {
            "tool": proposal.tool_name,
            "input": proposal.tool_args,
            "ai_output": proposal.ai_result,
            "execution_time": proposal.execution_time,
            "status": "completed",
        }
    
    @staticmethod
    def get_pending_reviews(user_id: Optional[int] = None) -> List[Proposal]:
        """Get proposals pending review."""
        queryset = Proposal.objects.filter(
            status=ProposalStatus.PENDING_REVIEW.value
        )
        
        if user_id:
            queryset = queryset.filter(user_id=user_id)
        
        return list(queryset.order_by("created_at"))
    
    @staticmethod
    def get_user_proposals(user_id: int, status: Optional[ProposalStatus] = None) -> List[Proposal]:
        """Get user's proposals."""
        queryset = Proposal.objects.filter(user_id=user_id)
        
        if status:
            queryset = queryset.filter(status=status.value)
        
        return list(queryset.order_by("-created_at"))
    
    @staticmethod
    def cleanup_expired() -> int:
        """Clean up expired proposals."""
        expired = Proposal.objects.filter(
            status=ProposalStatus.PENDING_REVIEW.value,
            expires_at__lt=timezone.now()
        )
        
        count = expired.count()
        expired.update(status=ProposalStatus.EXPIRED.value)
        
        return count
    
    @staticmethod
    def get_stats() -> Dict:
        """Get proposal management statistics."""
        from django.db.models import Count
        
        stats = {
            "total": Proposal.objects.count(),
            "pending_review": Proposal.objects.filter(
                status=ProposalStatus.PENDING_REVIEW.value
            ).count(),
            "approved": Proposal.objects.filter(
                status=ProposalStatus.APPROVED.value
            ).count(),
            "completed": Proposal.objects.filter(
                status=ProposalStatus.COMPLETED.value
            ).count(),
            "rejected": Proposal.objects.filter(
                status=ProposalStatus.REJECTED.value
            ).count(),
            "expired": Proposal.objects.filter(
                status=ProposalStatus.EXPIRED.value
            ).count(),
        }
        
        return stats
# Global proposal manager instance
_proposal_manager = ProposalManager()


def create_proposal(proposal_data: Dict) -> Proposal:
    """Convenience function to create a proposal."""
    return ProposalManager.create(proposal_data)


def review_proposal(proposal_id: int, reviewer_id: int, status: ProposalStatus, comments: str = "") -> Proposal:
    """Convenience function to review a proposal."""
    return ProposalManager.review(proposal_id, reviewer_id, status, comments)


def get_pending_proposals(user_id: Optional[int] = None) -> List[Proposal]:
    """Get pending review proposals."""
    return ProposalManager.get_pending_reviews(user_id)


def get_proposal_stats() -> Dict:
    """Get proposal management statistics."""
    return ProposalManager.get_stats()


def cleanup_expired_proposals() -> int:
    """Clean up expired proposals."""
    return ProposalManager.cleanup_expired()
