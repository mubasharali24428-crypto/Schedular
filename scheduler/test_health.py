"""System health page: read-only snapshot, admin-only."""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client

from scheduler import health_report as health
from scheduler.models_version import AppUser

pytestmark = pytest.mark.django_db


def test_collect_has_all_sections():
    data = health.collect()
    assert set(data) >= {"database", "migrations_applied", "backups",
                         "webhooks", "conversations", "llm_budget"}
    assert data["database"]["engine"]
    assert data["conversations"]["active"] == 0


def test_admin_sees_the_health_page():
    admin = User.objects.create_superuser("h-admin", password="test")
    client = Client()
    client.force_login(admin)
    response = client.get("/settings/health/")
    assert response.status_code == 200
    body = response.content.decode()
    for label in ("Database &amp; migrations", "Backups", "Webhooks", "Assistant"):
        assert label in body


def test_teacher_is_forbidden():
    teacher = User.objects.create_user("h-teacher")
    AppUser.objects.create(user=teacher, name="h-teacher", department="CSE")
    client = Client()
    client.force_login(teacher)
    assert client.get("/settings/health/").status_code == 403
