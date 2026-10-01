"""P19 — erp_backfill: report counts, dry-run zero-write, confirm writes + idempotent, reject matrix."""
from __future__ import annotations

import os
from io import StringIO

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import CommandError, call_command  # noqa: E402

from scheduler.management.commands.erp_backfill import _missing  # noqa: E402
from scheduler.models import Room, Session  # noqa: E402
from scheduler.models_audit import AuditLog  # noqa: E402


@pytest.fixture(scope="module")
def data():
    call_command("migrate", verbosity=0)
    Room.objects.create(code="EB-R1", capacity=10, type="theory", home_dept="CSE")
    Room.objects.create(code="EB-R2", capacity=10, type="theory", home_dept="CSE", erp_id="ERP-R2")
    Session.objects.create(code="EB-S1", course="C", duration_min=60, section_ids=["A"], combined_strength=5)
    Session.objects.create(code="EB-S2", course="C", duration_min=60, section_ids=["A"],
                           combined_strength=5, erp_id="ERP-S2")
    yield
    Room.objects.filter(code__startswith="EB-").delete()
    Session.objects.filter(code__startswith="EB-").delete()
    AuditLog.objects.filter(actor="erp_backfill").delete()


def _run(*args):
    out = StringIO()
    call_command("erp_backfill", *args, stdout=out)
    return out.getvalue()


def _csv(tmp_path, rows):
    p = tmp_path / "erp.csv"
    p.write_text("entity,code,erp_id\n" + "".join(r + "\n" for r in rows))
    return str(p)


def test_report_counts_missing_per_entity(data):
    before = (Room.objects.count(), Session.objects.count(), AuditLog.objects.count())
    text = _run()
    assert "MISSING room EB-R1" in text and "MISSING session EB-S1" in text
    assert "EB-R2" not in text and "EB-S2" not in text  # filled rows never listed
    assert f"room: {len(_missing(Room))} missing erp_id" in text
    assert f"session: {len(_missing(Session))} missing erp_id" in text
    assert "zero writes" in text
    assert (Room.objects.count(), Session.objects.count(), AuditLog.objects.count()) == before


def test_dry_run_lists_would_set_and_writes_nothing(data, tmp_path):
    Room.objects.filter(code="EB-R1").update(erp_id=None)  # order-independent reset
    Session.objects.filter(code="EB-S1").update(erp_id=None)
    AuditLog.objects.filter(actor="erp_backfill").delete()
    text = _run("backfill", _csv(tmp_path, ["room,EB-R1,ERP-NEW", "session,EB-S1,ERP-NEW"]))
    assert "WOULD-SET room EB-R1 -> ERP-NEW" in text
    assert "WOULD-SET session EB-S1 -> ERP-NEW" in text
    assert "dry-run only — zero writes" in text
    assert Room.objects.get(code="EB-R1").erp_id is None
    assert Session.objects.get(code="EB-S1").erp_id is None
    assert not AuditLog.objects.filter(actor="erp_backfill").exists()


def test_confirm_writes_and_rerun_idempotent(data, tmp_path):
    path = _csv(tmp_path, ["room,EB-R1,ERP-NEW", "session,EB-S1,ERP-NEW"])
    assert "wrote 2 erp_ids, skipped 0 rejected" in _run("backfill", path, "--confirm")
    assert Room.objects.get(code="EB-R1").erp_id == "ERP-NEW"
    assert Session.objects.get(code="EB-S1").erp_id == "ERP-NEW"
    assert AuditLog.objects.filter(actor="erp_backfill", entity_id="EB-R1").exists()
    n = (Room.objects.count(), Session.objects.count())
    _run("backfill", path, "--confirm")  # re-run: same state, no dupes
    assert (Room.objects.count(), Session.objects.count()) == n
    assert Room.objects.get(code="EB-R1").erp_id == "ERP-NEW"


def test_reject_matrix_dup_unknown_blank_bad_entity(data, tmp_path):
    path = _csv(tmp_path, ["room,EB-R1,ERP-NEW", "room,EB-R1,ERP-DUP", "room,EB-NOPE,ERP-X",
                           "session,EB-S1,", "window,EB-R1,ERP-X"])
    text = _run("backfill", path, "--confirm")
    assert "REJECT row 3 (EB-R1): duplicate row for room (first wins)" in text
    assert "REJECT row 4 (EB-NOPE): unknown room code" in text
    assert "REJECT row 5 (EB-S1): blank erp_id (never clears)" in text
    assert "REJECT row 6 (EB-R1): bad entity 'window' (room/session only)" in text
    assert "wrote 1 erp_ids, skipped 4 rejected" in text
    assert Room.objects.get(code="EB-R1").erp_id == "ERP-NEW"  # first wins, rejects wrote nothing


def test_usage_errors(data, tmp_path):
    with pytest.raises(CommandError, match="needs a CSV path"):
        _run("backfill")
    with pytest.raises(CommandError, match="takes no CSV path"):
        _run("report", "x.csv")
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b,c\n")
    with pytest.raises(CommandError, match="bad header"):
        _run("backfill", str(bad))
