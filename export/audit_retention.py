"""A5 P47 — audit retention helpers. Pure logic only; deletion is an operator
step (see docs/runbook.md). Same-table rows (incl. notify_failed/notify_test)
need no special-casing: retention keys on `at` alone."""
from __future__ import annotations

from datetime import datetime, timedelta

from django.utils import timezone


def retention_cutoff(days: int, now: datetime | None = None) -> datetime:
    """`now - days`; `now` defaults to `timezone.now()` (always tz-aware)."""
    if now is None:
        now = timezone.now()
    if timezone.is_naive(now):
        now = timezone.make_aware(now, timezone.get_current_timezone())
    return now - timedelta(days=days)


def _at(row):
    """ORM rows carry `.at`; plain rows use `at` (or `created_at`)."""
    if isinstance(row, dict):
        return row.get("at", row.get("created_at"))
    return getattr(row, "at", getattr(row, "created_at", None))


def select_for_delete(qs_or_list, cutoff: datetime):
    """Rows with `at <= cutoff` (boundary inclusive) flagged for deletion.

    Querysets filter in-DB (`at__lte`); plain lists filter in memory."""
    if hasattr(qs_or_list, "filter"):
        return qs_or_list.filter(at__lte=cutoff)
    return [row for row in qs_or_list if _at(row) <= cutoff]
