"""Batch 4 tests — monitoring and metrics endpoints."""

import pytest
from django.test import RequestFactory


@pytest.fixture
def factory():
    return RequestFactory()


pytestmark = pytest.mark.django_db


class TestHealthMetrics:
    """Tests for /metrics/ and /metrics/db_size/ endpoints."""

    def test_metrics_returns_counts(self, factory):
        from scheduler.health import metrics

        request = factory.get("/metrics/")
        response = metrics(request)

        assert response.status_code == 200
        import json
        data = json.loads(response.content)
        assert "scheduler_published_versions" in data

    def test_metrics_degraded_on_db_error(self, factory, monkeypatch):
        from scheduler.health import metrics
        from django.db import DatabaseError

        def raise_error(*args, **kwargs):
            raise DatabaseError("connection refused")

        request = factory.get("/metrics/")

        # Temporarily break the DB
        from django.db import connection
        orig = connection.cursor
        monkeypatch.setattr(connection, "cursor", lambda *a, **kw: raise_error())

        response = metrics(request)
        assert response.status_code == 503

    def test_db_size_endpoint(self, factory):
        from scheduler.health import db_size_estimate

        request = factory.get("/metrics/db_size/")
        response = db_size_estimate(request)

        assert response.status_code == 200
        import json
        data = json.loads(response.content)
        assert "sessions" in data
        assert "rooms" in data
        assert "assignments" in data

    def test_db_size_degraded_on_error(self, factory, monkeypatch):
        from scheduler.health import db_size_estimate
        from django.db import DatabaseError

        request = factory.get("/metrics/db_size/")

        from django.db import connection
        monkeypatch.setattr(connection, "cursor", lambda *a, **kw: (_ for _ in ()).throw(DatabaseError("down")))

        response = db_size_estimate(request)
        assert response.status_code == 503


class TestUrlRouting:
    """Tests for metrics URL routing."""

    def test_metrics_urls_resolve(self):
        from django.urls import reverse

        metrics_url = reverse("metrics")
        assert metrics_url == "/metrics/"

        db_url = reverse("db_size_estimate")
        assert db_url == "/metrics/db_size/"
