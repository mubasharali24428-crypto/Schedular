"""A5 P47 — audit retention cutoff/select + audit CSV export."""
from __future__ import annotations

import csv
import io
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from datetime import timedelta  # noqa: E402

from django.utils import timezone  # noqa: E402

from export.audit_export import HEADER, to_csv  # noqa: E402
from export.audit_retention import retention_cutoff, select_for_delete  # noqa: E402
from scheduler.models_audit import AuditLog  # noqa: E402

ACTOR = "p47-retention-probe"


def test_cutoff_math_exact_boundary_tz_aware():
    now = timezone.now()
    assert retention_cutoff(30, now=now) == now - timedelta(days=30)
    assert retention_cutoff(0, now=now) == now
    assert timezone.is_aware(retention_cutoff(30, now=now))
    assert timezone.is_aware(retention_cutoff(7))  # default now branch


def test_select_flags_old_keeps_new_orm():
    cutoff = retention_cutoff(30)
    old = AuditLog.objects.create(actor=ACTOR, action="noop", entity="Probe", entity_id="old")
    new = AuditLog.objects.create(actor=ACTOR, action="noop", entity="Probe", entity_id="new")
    AuditLog.objects.filter(pk=old.pk).update(at=cutoff - timedelta(seconds=1))
    AuditLog.objects.filter(pk=new.pk).update(at=cutoff + timedelta(days=1))
    try:
        flagged = set(select_for_delete(
            AuditLog.objects.filter(actor=ACTOR), cutoff).values_list("id", flat=True))
        assert old.pk in flagged and new.pk not in flagged
        AuditLog.objects.filter(pk=new.pk).update(at=cutoff)  # inclusive boundary
        flagged = set(select_for_delete(
            AuditLog.objects.filter(actor=ACTOR), cutoff).values_list("id", flat=True))
        assert new.pk in flagged
        AuditLog.objects.filter(pk=new.pk).update(  # notify rows: same table, no special-casing
            action="notify_failed", at=cutoff - timedelta(days=1))
        flagged = set(select_for_delete(
            AuditLog.objects.filter(actor=ACTOR), cutoff).values_list("id", flat=True))
        assert new.pk in flagged
    finally:
        AuditLog.objects.filter(actor=ACTOR).delete()


def test_select_plain_list_and_boundary():
    cutoff = retention_cutoff(30)
    rows = [
        {"actor": "a", "at": cutoff - timedelta(seconds=1)},
        {"actor": "b", "at": cutoff + timedelta(seconds=1)},
        {"actor": "c", "created_at": cutoff},
    ]
    assert [r["actor"] for r in select_for_delete(rows, cutoff)] == ["a", "c"]


def test_to_csv_header_row_and_empty():
    assert to_csv([]) == "actor,action,entity,entity_id,ip,created_at\r\n"
    out = to_csv([{"actor": "a", "action": "create", "entity": "Room",
                   "entity_id": "R1", "ip": "1.2.3.4", "created_at": "2026-10-02T00:00:00+00:00"}])
    parsed = list(csv.reader(io.StringIO(out)))
    assert parsed[0] == HEADER
    assert parsed[1] == ["a", "create", "Room", "R1", "1.2.3.4", "2026-10-02T00:00:00+00:00"]
    orm_shaped = to_csv([{"actor": "a", "action": "x", "entity": "E",
                           "entity_id": "1", "ip_address": "9.9.9.9", "at": "t"}])
    assert list(csv.reader(io.StringIO(orm_shaped)))[1][4:] == ["9.9.9.9", "t"]
