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

from django.db import connection
from django.http import JsonResponse


def healthz(request):
    """Liveness: process is up."""
    return JsonResponse({"status": "ok", "service": "scheduler", "version": "pilot"})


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
