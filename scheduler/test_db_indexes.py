"""P74 (A1) — DB index review pins: each hot query pattern uses its index.

Five indexes added in migration 0012 (each names its query in the model Meta):
Section(department, semester), Room(home_dept), AuditLog(entity, -at),
ChangeRequest(status), AppUser(role). EXPLAIN assertions are SQLite-specific
and skip cleanly on other backends. Repo idiom: plain pytest on the dev DB.
"""
from __future__ import annotations

import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402
from django.db import connection  # noqa: E402

from scheduler.models import ChangeRequest, Room  # noqa: E402
from scheduler.models_audit import AuditLog  # noqa: E402
from scheduler.models_section import Section  # noqa: E402
from scheduler.models_version import AppUser  # noqa: E402


@pytest.fixture(scope="module")
def p74_rows():
    call_command("migrate", verbosity=0)
    section = Section.objects.create(code="P74-SEC", semester="P74", department="P74-DEPT")
    room = Room.objects.create(code="P74-R", capacity=60, type="theory", home_dept="P74-DEPT")
    log = AuditLog.objects.create(actor="p74", action="publish", entity="P74-Entity", entity_id="1")
    request = ChangeRequest.objects.create(teacher="p74-teacher", status="pending")
    user = AppUser.objects.create(name="p74-teacher", role="teacher")
    yield
    for obj in (user, request, log, room, section):
        obj.delete()


def plan_for(sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute("EXPLAIN QUERY PLAN " + sql, params)
        return " ".join(str(row) for row in cursor.fetchall())


def test_all_five_indexes_registered():
    expected = {
        Section: {"section_dept_sem_idx"},
        Room: {"room_home_dept_idx"},
        AuditLog: {"auditlog_entity_at_idx"},
        ChangeRequest: {"changerequest_status_idx"},
        AppUser: {"appuser_role_idx"},
    }
    for model, names in expected.items():
        index_names = {idx.name for idx in model._meta.indexes}
        assert names <= index_names, f"{model.__name__} missing {names - index_names}"


@pytest.mark.skipif(connection.vendor != "sqlite", reason="EXPLAIN assertions are SQLite-specific")
def test_section_dept_semester_seeks(p74_rows):
    plan = plan_for(
        "SELECT * FROM scheduler_section WHERE department = %s AND semester = %s",
        ("P74-DEPT", "P74"))
    assert "section_dept_sem_idx" in plan
    assert Section.objects.filter(department="P74-DEPT", semester="P74").count() == 1


@pytest.mark.skipif(connection.vendor != "sqlite", reason="EXPLAIN assertions are SQLite-specific")
def test_room_home_dept_seeks(p74_rows):
    plan = plan_for("SELECT * FROM scheduler_room WHERE home_dept = %s", ("P74-DEPT",))
    assert "room_home_dept_idx" in plan
    assert Room.objects.filter(home_dept="P74-DEPT").count() == 1


@pytest.mark.skipif(connection.vendor != "sqlite", reason="EXPLAIN assertions are SQLite-specific")
def test_auditlog_entity_orders_without_temp_btree(p74_rows):
    plan = plan_for(
        "SELECT * FROM scheduler_auditlog WHERE entity = %s ORDER BY at DESC", ("P74-Entity",))
    assert "auditlog_entity_at_idx" in plan
    assert "TEMP B-TREE" not in plan
    assert AuditLog.objects.filter(entity="P74-Entity").count() == 1


@pytest.mark.skipif(connection.vendor != "sqlite", reason="EXPLAIN assertions are SQLite-specific")
def test_changerequest_status_seeks(p74_rows):
    plan = plan_for("SELECT * FROM scheduler_changerequest WHERE status = %s", ("pending",))
    assert "changerequest_status_idx" in plan
    assert ChangeRequest.objects.filter(status="pending").count() >= 1


@pytest.mark.skipif(connection.vendor != "sqlite", reason="EXPLAIN assertions are SQLite-specific")
def test_appuser_role_seeks(p74_rows):
    plan = plan_for("SELECT * FROM scheduler_appuser WHERE role = %s", ("teacher",))
    assert "appuser_role_idx" in plan
    assert AppUser.objects.filter(role="teacher").count() >= 1
