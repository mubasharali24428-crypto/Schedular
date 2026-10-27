"""Read-only system health snapshot for the admin health page.

Distinct from scheduler/health.py (the liveness/readiness probes). Defensive by
design: any single probe that fails yields None instead of raising, so the page
still renders. Nothing here writes.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone as dt_timezone
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.utils import timezone

_BACKUP_SUFFIXES = (".sqlite3", ".pgdump")


def _database() -> dict:
    sd = connection.settings_dict
    engine = sd.get("ENGINE", "") or ""
    short = engine.rsplit(".", 1)[-1].replace("sqlite3", "sqlite") or "unknown"
    size = None
    name = sd.get("NAME")
    if engine.endswith("sqlite3") and name and os.path.exists(name):
        try:
            size = os.path.getsize(name)
        except OSError:
            size = None
    return {"engine": short, "size_bytes": size}


def _migrations_applied():
    try:
        from django.db.migrations.recorder import MigrationRecorder
        return len(MigrationRecorder(connection).applied_migrations())
    except Exception:  # noqa: BLE001 — a probe, never a page-killer
        return None


def _backups() -> dict:
    folder = Path(settings.BASE_DIR) / "backups"
    files = []
    if folder.exists():
        files = [p for p in folder.glob("db.*")
                 if p.name.endswith(_BACKUP_SUFFIXES) and p.is_file()]
    if not files:
        return {"count": 0, "newest": None, "newest_age_hours": None}
    newest = max(files, key=lambda p: p.stat().st_mtime)
    age = (timezone.now()
           - datetime.fromtimestamp(newest.stat().st_mtime, dt_timezone.utc)).total_seconds() / 3600
    return {"count": len(files), "newest": newest.name, "newest_age_hours": round(age, 1)}


def _webhooks() -> dict:
    try:
        from scheduler.models_notify import WebhookEndpoint
        from scheduler.models_publish import WebhookDelivery
        return {
            "endpoints_active": WebhookEndpoint.objects.filter(active=True).count(),
            "deliveries_failed": WebhookDelivery.objects.filter(ok=False).count(),
            "deliveries_pending": WebhookDelivery.objects.filter(
                ok=False, delivered_at__isnull=True).count(),
        }
    except Exception:  # noqa: BLE001
        return {"endpoints_active": None, "deliveries_failed": None,
                "deliveries_pending": None}


def _conversations() -> dict:
    try:
        from scheduler.models_ai_conversation import Conversation
        return {"active": Conversation.objects.filter(archived=False).count(),
                "archived": Conversation.objects.filter(archived=True).count()}
    except Exception:  # noqa: BLE001
        return {"active": None, "archived": None}


def _budget() -> dict:
    return {"daily_limit": int(getattr(settings, "SCHED_LLM_DAILY_CALLS", 0) or 0)}


def collect() -> dict:
    return {
        "database": _database(),
        "migrations_applied": _migrations_applied(),
        "backups": _backups(),
        "webhooks": _webhooks(),
        "conversations": _conversations(),
        "llm_budget": _budget(),
    }
