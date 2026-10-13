"""Health probes — FaceScope `/api/health` + `/api/ready` pattern (P69).

`healthz` is cheap liveness (the process answers). `readyz` additionally proves
the database answers, bounded and never leaking driver details: 200 only when
everything the app needs is usable, 503 otherwise. Ops/CI/cron hit these.

Orchestrator contract (P69 degraded mode): liveness failing means the process
is wedged, so the orchestrator restarts it; readiness 503 means "pull out of
rotation but keep serving in-flight" — the body names the failed check, so a
down database never reads as a dead process. Unhealthy dependency is 503,
never 500.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from django.db import connection
from django.http import JsonResponse
from django.utils import timezone


def _commit() -> str:
    """Code this process loaded: APP_COMMIT (images have no .git), else git HEAD, else unknown.

    Read once at import, so after a restart it names the code now running; deploy.sh's smoke
    compares it with the checkout to catch a restart that never happened (R2.1).
    """
    if os.environ.get("APP_COMMIT"):
        return os.environ["APP_COMMIT"]
    try:
        return subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"], cwd=Path(__file__).resolve().parent.parent,
            capture_output=True, text=True, timeout=5, check=True).stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


COMMIT = _commit()


def healthz(request):
    """Liveness: process is up."""
    return JsonResponse(
        {"status": "ok", "service": "scheduler", "version": "pilot", "commit": COMMIT})


def readyz(request):
    """Readiness: database answers SELECT 1. 200 ok, else 503 degraded."""
    checks = {"database": "down"}
    try:
        connection.ensure_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001 — any failure means "not ready", never 500
        checks["database"] = "down"
    ready = all(v == "ok" for v in checks.values())
    return JsonResponse(
        {
            "status": "ok" if ready else "degraded",
            "service": "scheduler",
            "database": checks["database"],
            "checks": checks,
        },
        status=200 if ready else 503,
    )


def metrics(request):
    """Export app-level metrics for Prometheus-style scraping.

    Returns counts of published versions, active proposals, and pending
    change requests. Safe for anonymous scraping (no PII).
    """
    from scheduler.models import TimetableVersion
    from scheduler.models_version import AppUser
    from ai.proposal_manager import Proposal

    now = timezone.now()

    try:
        published_count = TimetableVersion.objects.filter(state="published").count()
        draft_count = TimetableVersion.objects.filter(state="draft").count()
        pending_proposals = Proposal.objects.filter(status="pending").count()
        user_count = AppUser.objects.count()
    except Exception:
        return JsonResponse({"status": "degraded", "error": "database unavailable"}, status=503)

    return JsonResponse({
        "scheduler_published_versions": published_count,
        "scheduler_draft_versions": draft_count,
        "scheduler_pending_proposals": pending_proposals,
        "scheduler_user_count": user_count,
        "scheduler_timestamp": now.isoformat(),
    })


def db_size_estimate(request):
    """Estimate database row counts for capacity planning."""
    from django.db import connection

    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT COUNT(*) FROM scheduler_session")
            session_count = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM scheduler_room")
            room_count = cursor.fetchone()[0]
            cursor.execute("SELECT COUNT(*) FROM scheduler_assignment")
            assignment_count = cursor.fetchone()[0]
    except Exception:
        return JsonResponse({"status": "degraded", "error": "database unavailable"}, status=503)

    return JsonResponse({
        "sessions": session_count,
        "rooms": room_count,
        "assignments": assignment_count,
        "estimated_kb": session_count * 2 + room_count * 1 + assignment_count * 0.5,
    })
