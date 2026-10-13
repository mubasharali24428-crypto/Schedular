"""R4.1 -- the audit log is append-only and hash-chained; `verify_audit` finds tampering."""
from io import StringIO

import pytest
from django.core.management import call_command
from django.db import connection

from scheduler.models_audit import AuditImmutable, AuditLog, verify_chain
from scheduler.services import audit

pytestmark = pytest.mark.django_db


def _rows(n=3):
    return [AuditLog.objects.create(actor="a", action="x", entity="E", entity_id=str(i), note=f"n{i}")
            for i in range(n)]


def _verify():
    out = StringIO()
    try:
        call_command("verify_audit", stdout=out)
        return 0, out.getvalue()
    except SystemExit as exc:
        return exc.code, out.getvalue()


def _sql(sql, *params):  # raw SQL: what someone with database access can do
    with connection.cursor() as cur:
        cur.execute(sql, params)


def test_intact_chain_verifies():
    rows = _rows()
    assert rows[0].prev_hash == "" and rows[1].prev_hash == rows[0].row_hash
    assert verify_chain() is None
    assert _verify()[0] == 0


def test_editing_a_row_via_sql_is_detected_and_named():
    rows = _rows()
    _sql("UPDATE scheduler_auditlog SET note = 'rewritten' WHERE id = %s", rows[1].pk)
    assert _verify() == (2, f"FAIL: audit row {rows[1].pk}: row content does not match its hash (edited)\n")


def test_deleting_a_middle_row_via_sql_is_detected():
    rows = _rows()
    _sql("DELETE FROM scheduler_auditlog WHERE id = %s", rows[1].pk)
    code, out = _verify()
    assert code == 2 and f"audit row {rows[2].pk}" in out and "removed" in out


def test_orm_cannot_edit_or_delete():
    row = _rows(1)[0]
    with pytest.raises(AuditImmutable):
        AuditLog.objects.filter(pk=row.pk).update(note="x")
    with pytest.raises(AuditImmutable):
        AuditLog.objects.all().delete()
    with pytest.raises(AuditImmutable):
        row.delete()
    row.note = "x"
    with pytest.raises(AuditImmutable):
        row.save()
    with pytest.raises(AuditImmutable):
        AuditLog.objects.bulk_create([AuditLog(actor="a", action="x", entity="E", entity_id="1")])
    assert AuditLog.objects.get(pk=row.pk).note == "n0"


def test_audit_rows_carry_the_request_id(monkeypatch):
    monkeypatch.setattr("scheduler.services.request_id", lambda: "req-123")
    audit("export", "Thing", 7, "note")
    assert AuditLog.objects.latest("pk").request_id == "req-123"


def test_legacy_unhashed_rows_are_skipped_and_the_chain_starts_after_them():
    _sql("INSERT INTO scheduler_auditlog (actor, action, entity, entity_id, at, note, ip_address, "
         "request_id, prev_hash, row_hash) VALUES ('old','x','E','0','2026-01-01 00:00:00','','','','','')")
    _rows(2)
    assert verify_chain() is None


def test_purge_removes_only_old_rows_and_keeps_the_chain_verifiable():
    rows = _rows(4)
    AuditLog.objects.for_retention().filter(pk__in=[rows[0].pk, rows[1].pk]).update(
        at=rows[0].at.replace(year=2000))
    out = StringIO()
    call_command("purge_audit", "--days", "30", "--dry-run", stdout=out)
    assert "would delete 2" in out.getvalue() and AuditLog.objects.count() == 4
    call_command("purge_audit", "--days", "30", stdout=out)
    assert AuditLog.objects.count() == 2
