"""Audit log CSV export (admin-only browse already covered elsewhere)."""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client

from scheduler.models_audit import AuditLog, audit_entry

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_client():
    admin = User.objects.create_superuser("audit-admin", password="test")
    AuditLog.objects.create(**audit_entry(actor="tester", action="import_apply",
                                          entity="Room", entity_id="R1", note="3 rows"))
    AuditLog.objects.create(**audit_entry(actor="tester", action="publish",
                                          entity="TimetableVersion", entity_id="9"))
    client = Client()
    client.force_login(admin)
    return client


def test_csv_export_has_header_and_rows(admin_client):
    response = admin_client.get("/audit/?format=csv")
    assert response["Content-Type"] == "text/csv"
    assert "attachment" in response["Content-Disposition"]
    body = response.content.decode()
    assert body.splitlines()[0] == "at,actor,action,entity,entity_id,note"
    assert "import_apply" in body and "publish" in body


def test_csv_export_respects_the_search_filter(admin_client):
    body = admin_client.get("/audit/?format=csv&q=import_apply").content.decode()
    assert "import_apply" in body and "publish" not in body
