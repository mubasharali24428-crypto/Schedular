"""P69 — probe contracts: liveness shape, readiness ok/degraded, never-500."""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.db import OperationalError  # noqa: E402
from django.test import Client  # noqa: E402

from scheduler import health  # noqa: E402


def test_healthz_is_pure_liveness():
    response = Client().get("/healthz/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "scheduler", "version": "pilot"}


def test_readyz_ok_on_live_db():
    response = Client().get("/readyz/")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok" and body["service"] == "scheduler"
    assert body["database"] == "ok" and body["checks"] == {"database": "ok"}


def test_readyz_degraded_when_db_down(monkeypatch):
    def boom():
        raise OperationalError("db gone")

    monkeypatch.setattr(health.connection, "ensure_connection", boom)
    response = Client().get("/readyz/")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "degraded"
    assert body["database"] == "down" and body["checks"] == {"database": "down"}


def test_probes_never_500():
    client = Client()
    assert client.get("/healthz/?next=/nonexistent").status_code == 200
    assert client.get("/readyz/?next=/nonexistent").status_code in (200, 503)
    assert client.post("/readyz/").status_code in (200, 503)
    assert client.get("/readyz-nope/").status_code == 404
