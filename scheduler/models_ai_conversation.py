"""A4 S9b — Conversation and tool usage analytics models.

Stores AI assistant conversation history (user/tutor messages + tool calls) and
aggregated tool usage metrics for analytics and audit.
"""

from __future__ import annotations

from django.db import models
from django.contrib.auth import get_user_model

User = get_user_model()


class Conversation(models.Model):
    """A conversation thread between a user and the AI assistant."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="ai_conversations")
    title = models.CharField(max_length=200, help_text="Auto-summarized title")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    archived = models.BooleanField(default=False)

    class Meta:
        ordering = ["-updated_at"]
        indexes = [
            models.Index(fields=["user", "-updated_at"]),
            models.Index(fields=["user", "archived", "-updated_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.title} (user={self.user.username})"


class ConversationMessage(models.Model):
    """A single message in a conversation: user, assistant, or tool result."""

    ROLE_CHOICES = [
        ("user", "User"),
        ("assistant", "Assistant"),
        ("tool", "Tool Result"),
        ("system", "System"),
    ]

    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    role = models.CharField(max_length=10, choices=ROLE_CHOICES)
    content = models.TextField(help_text="Raw message content")
    tool_name = models.CharField(max_length=60, blank=True, help_text="Tool invoked, if role=tool")
    tool_args = models.JSONField(default=dict, blank=True, help_text="Arguments passed to the tool")
    token_count = models.PositiveIntegerField(default=0, help_text="Approximate tokens for this message")
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["timestamp"]

    def __str__(self) -> str:
        return f"{self.role} @ {self.timestamp:%H:%M:%S}"


class ToolUsageLog(models.Model):
    """Logs every AI tool execution for analytics and debugging."""

    tool_name = models.CharField(max_length=60)
    user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="tool_usages"
    )
    conversation = models.ForeignKey(
        Conversation, on_delete=models.SET_NULL, null=True, blank=True, related_name="tool_usages"
    )
    success = models.BooleanField()
    execution_time_ms = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True)
    input_args = models.JSONField(default=dict, help_text="Sanitized args (no PII)")
    result_summary = models.TextField(blank=True, help_text="Brief summary of result")
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [
            models.Index(fields=["tool_name", "-timestamp"]),
            models.Index(fields=["user", "-timestamp"]),
            models.Index(fields=["-timestamp", "success"]),
        ]

    def __str__(self) -> str:
        status = "✓" if self.success else "✗"
        return f"{status} {self.tool_name} @ {self.timestamp:%H:%M:%S}"


class ToolUsageAggregate(models.Model):
    """Daily aggregate metrics per tool for dashboarding."""

    tool_name = models.CharField(max_length=60)
    date = models.DateField()
    call_count = models.PositiveIntegerField(default=0)
    success_count = models.PositiveIntegerField(default=0)
    avg_execution_ms = models.PositiveIntegerField(default=0)
    last_error = models.TextField(blank=True)

    class Meta:
        unique_together = ["tool_name", "date"]
        ordering = ["-date", "tool_name"]

    def __str__(self) -> str:
        rate = (self.success_count / self.call_count * 100) if self.call_count else 0
        return f"{self.tool_name} {self.date}: {rate:.0f}% success ({self.call_count} calls)"
