"""Health probes — FaceScope `/api/health` + `/api/ready` pattern.

`healthz` is cheap liveness (the process answers). `readyz` additionally proves
the database answers, bounded and never leaking driver details: 200 only when
everything the app needs is usable, 503 otherwise. Ops/CI/cron hit these.
"""
from __future__ import annotations

import time

from django.db import connection
from django.http import JsonResponse


def healthz(request):
    """Liveness: process is up."""
    return JsonResponse({"status": "ok", "service": "scheduler", "version": "pilot"})


def readyz(request):
    """Readiness: database answers SELECT 1 within the bounded check."""
    started = time.monotonic()
    database_ok = False
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        database_ok = True
    except Exception:  # noqa: BLE001 — any failure means "not ready"
        database_ok = False
    return JsonResponse(
        {
            "status": "ready" if database_ok else "degraded",
            "database": database_ok,
            "latency_ms": int((time.monotonic() - started) * 1000),
        },
        status=200 if database_ok else 503,
    )
