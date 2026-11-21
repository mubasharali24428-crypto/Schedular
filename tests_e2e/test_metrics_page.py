"""B1-1: the HTML /metrics/html/ page is writer-only and reads the JSON probes."""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db


def _login(user):
    client = Client()
    client.force_login(user)
    return client


def test_anonymous_is_sent_to_login():
    response = Client().get(reverse("ui:metrics_page"))
    assert response.status_code == 302
    assert reverse("login") in response["Location"]


def test_teacher_is_refused():
    teacher = User.objects.create_user("metrics-teacher", password="Metrics-Teacher-2026!")
    assert _login(teacher).get(reverse("ui:metrics_page")).status_code == 403


def test_writer_sees_both_probes():
    admin = User.objects.create_superuser("metrics-admin", password="Metrics-Admin-2026!")
    response = _login(admin).get(reverse("ui:metrics_page"))
    assert response.status_code == 200
    body = response.content.decode()
    for key in ("scheduler_published_versions", "scheduler_user_count", "sessions", "estimated_kb"):
        assert key in body


def test_json_probe_stays_anonymous():
    """The scraper contract is unchanged: /metrics/ still answers JSON without a login."""
    response = Client().get(reverse("metrics"))
    assert response.status_code == 200
    assert response["Content-Type"].startswith("application/json")
