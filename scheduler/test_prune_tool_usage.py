"""L-8 — the tool-usage log gets a retention command like conversations do."""
from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from scheduler.models_ai_conversation import ToolUsageLog

pytestmark = pytest.mark.django_db


def _row(tool: str, days_ago: int):
    row = ToolUsageLog.objects.create(tool_name=tool, success=True)
    ToolUsageLog.objects.filter(pk=row.pk).update(
        timestamp=timezone.now() - timedelta(days=days_ago))
    return row


def test_dry_run_reports_without_deleting():
    _row("old", 100)
    _row("new", 1)
    out = StringIO()
    call_command("prune_tool_usage", "--days", "30", stdout=out)
    assert "DRY RUN: 1 tool-usage row(s)" in out.getvalue()
    assert ToolUsageLog.objects.count() == 2


def test_confirm_deletes_only_rows_past_the_window():
    old = _row("old", 100)
    fresh = _row("new", 1)
    call_command("prune_tool_usage", "--days", "30", "--confirm", stdout=StringIO())
    remaining = set(ToolUsageLog.objects.values_list("pk", flat=True))
    assert remaining == {fresh.pk} and old.pk not in remaining


def test_days_is_required_and_positive():
    with pytest.raises(CommandError):
        call_command("prune_tool_usage", stdout=StringIO())
    with pytest.raises(CommandError):
        call_command("prune_tool_usage", "--days", "0", stdout=StringIO())
