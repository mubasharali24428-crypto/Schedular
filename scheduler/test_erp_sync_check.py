"""P52 — erp_sync_check: missing/mismatch/orphan buckets, rejects, empty export, --confirm refused, zero writes."""
from __future__ import annotations

import os
from io import StringIO

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402

from scheduler.models import Room, Session  # noqa: E402
from scheduler.models_audit import AuditLog  # noqa: E402


@pytest.fixture(scope="module")
def data():
    call_command("migrate", verbosity=0)
    Room.objects.create(code="ES-R1", capacity=10, type="theory", home_dept="CSE")
    Room.objects.create(code="ES-R2", capacity=10, type="theory", home_dept="CSE", erp_id="ERP-R2")
    Session.objects.create(code="ES-S1", course="C", duration_min=60, section_ids=["A"], combined_strength=5)
    Session.objects.create(code="ES-S2", course="C", duration_min=60, section_ids=["A"],
                           combined_strength=5, erp_id="ERP-S2")
    yield
    Room.objects.filter(code__startswith="ES-").delete()
    Session.objects.filter(code__startswith="ES-").delete()


def _run(*args):
    out = StringIO()
    call_command("erp_sync_check", *args, stdout=out)
    return out.getvalue()


def _csv(tmp_path, rows):
    p = tmp_path / "export.csv"
    p.write_text("entity,code,erp_id\n" + "".join(r + "\n" for r in rows))
    return str(p)


def _snap():
    return (sorted(Room.objects.values_list("code", "erp_id")),
            sorted(Session.objects.values_list("code", "erp_id")), AuditLog.objects.count())


def test_buckets_missing_mismatch_orphan(data, tmp_path):
    path = _csv(tmp_path, ["room,ES-R1,ERP-NEW", "room,ES-R2,ERP-DIFF", "session,ES-S1,ERP-S1",
                           "session,ES-S2,ERP-S2", "room,ES-NOPE,ERP-X", "session,ES-GHOST,ERP-Y"])
    text = _run(path)
    assert "MISSING room ES-R1" in text and "MISSING session ES-S1" in text
    assert "MISMATCH room ES-R2: db 'ERP-R2' != erp 'ERP-DIFF'" in text
    assert "MISMATCH session ES-S2" not in text  # exact match stays silent
    assert "ORPHAN room ES-NOPE" in text and "ORPHAN session ES-GHOST" in text
    assert "MISSING room ES-R2" not in text and "MISSING session ES-S2" not in text
    assert "1 mismatched, 2 orphaned" in text and "zero writes" in text


def test_unknown_entity_rejected_and_continues(data, tmp_path):
    text = _run(_csv(tmp_path, ["window,ES-R1,ERP-X", "room,ES-NOPE,ERP-X"]))
    assert "REJECT row 2 (ES-R1): bad entity 'window' (room/session only)" in text
    assert "ORPHAN room ES-NOPE" in text  # checker continued past the reject
    assert "0 mismatched, 1 orphaned" in text


def test_empty_export_all_db_missing(data, tmp_path):
    Room.objects.filter(code__startswith="ES-").update(erp_id=None)
    Session.objects.filter(code__startswith="ES-").update(erp_id=None)
    try:
        text = _run(_csv(tmp_path, []))
        es_missing = {l for l in text.splitlines() if l.startswith("MISSING") and "ES-" in l}
        assert len(es_missing) == 4  # every fixture row reports missing, nothing can match
        assert "0 mismatched, 0 orphaned" in text
    finally:
        Room.objects.filter(code="ES-R2").update(erp_id="ERP-R2")
        Session.objects.filter(code="ES-S2").update(erp_id="ERP-S2")


def test_confirm_refused_with_clean_message(data, tmp_path):
    before = _snap()
    text = _run(_csv(tmp_path, ["room,ES-R1,ERP-NEW"]), "--confirm")
    assert "REFUSED --confirm" in text and "erp_backfill" in text
    assert _snap() == before


def test_zero_writes(data, tmp_path):
    before = _snap()
    _run(_csv(tmp_path, ["room,ES-R1,ERP-NEW", "room,ES-R2,ERP-DIFF", "room,ES-NOPE,ERP-X"]))
    assert _snap() == before
