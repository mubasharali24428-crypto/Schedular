"""P14 — import_rooms: dry-run shape, confirm writes + idempotence, rejects, published guard."""
from __future__ import annotations

from io import StringIO

import pytest

from django.core.management import CommandError, call_command

from scheduler.management.commands.import_rooms import validate_row
from scheduler.models import Room
from scheduler.models_version import TimetableVersion
from scheduler.models_windows import RoomWindow

BASE = {"room_id": "IMP-R1", "erp_id": "", "capacity": "80", "type": "theory",
        "home_dept": "CSE", "windows": "MOCK:freshers Mon 09:00-12:00|Tue 09:00-12:00"}


pytestmark = pytest.mark.django_db


@pytest.fixture
def migrated(db):
    """Nothing to migrate: pytest-django's `db` builds the schema and rolls the
    test back, so the prefix-filter delete that used to sit here is redundant."""


def _csv(tmp_path, rows):
    p = tmp_path / "rooms.csv"
    p.write_text("room_id,erp_id,capacity,type,home_dept,windows\n" + "".join(r + "\n" for r in rows))
    return str(p)


def _row(**kw):
    return ",".join({**BASE, **kw}[c] for c in
                    ["room_id", "erp_id", "capacity", "type", "home_dept", "windows"])


def _run(*args):
    out = StringIO()
    call_command("import_rooms", *args, stdout=out)
    return out.getvalue()


def test_dry_run_reports_and_writes_nothing(migrated, tmp_path):
    before = Room.objects.count()
    text = _run(_csv(tmp_path, [_row(), _row(room_id="IMP-BAD", capacity="0")]))
    assert "OK row 2 (IMP-R1): 2 windows [MOCK:freshers]" in text
    assert "REJECT row 3 (IMP-BAD): bad capacity '0'" in text
    assert "1 ok, 1 rejected of 2 rows" in text and "zero writes" in text
    assert Room.objects.count() == before  # dry-run: zero writes


def test_confirm_writes_and_rerun_idempotent(migrated, tmp_path):
    path = _csv(tmp_path, [_row(), _row(room_id="IMP-R2", type="lab",
                                       windows="OFFICIAL:reg Wed 08:00-18:00")])
    text = _run(path, "--confirm", "--allow-published")
    assert "wrote 2 rooms, skipped 0 rejected" in text
    room = Room.objects.get(code="IMP-R1")
    assert [(w.days, w.start, w.end, w.applies_to) for w in room.window_rows.all()] == [
        ([0], "09:00", "12:00", "MOCK:freshers"), ([1], "09:00", "12:00", "MOCK:freshers")]
    counts = (Room.objects.filter(code__startswith="IMP-").count(), RoomWindow.objects.count())
    _run(path, "--confirm", "--allow-published")  # re-run: same state, no dupes
    assert (Room.objects.filter(code__startswith="IMP-").count(), RoomWindow.objects.count()) == counts


@pytest.mark.parametrize("field,reason", [
    ({"room_id": "R 101!"}, "unknown room_id format"), ({"capacity": "0"}, "bad capacity"),
    ({"capacity": "abc"}, "bad capacity"), ({"type": "Theory"}, "bad type"),
    ({"home_dept": ""}, "home_dept"), ({"windows": "Mon 09:00-10:00"}, "MOCK: or OFFICIAL:"),
    ({"windows": "MOCK:x Funday 09:00-10:00"}, "unknown day"),
    ({"windows": "MOCK:x Mon 9-5"}, "bad window syntax"),
    ({"windows": "MOCK:x Mon 07:30-08:30"}, "off-grid"), ({"windows": "MOCK:x Mon 09:15-10:15"}, "off-grid"),
    ({"windows": "MOCK:x Mon 09:00-19:00"}, "off-grid"), ({"windows": "MOCK:x Mon 10:00-09:00"}, "end<=start"),
    ({"windows": "MOCK:x Mon 09:00-09:00"}, "end<=start"), ({"windows": "", "type": "lab"}, "MOCK: or OFFICIAL:"),
])
def test_reject_matrix(migrated, field, reason):
    parsed, why = validate_row({**BASE, **field}, 7)
    assert parsed is None and reason in why  # every reject carries a non-empty reason


def test_theory_room_may_omit_windows_meaning_open_all_week(migrated):
    parsed, why = validate_row({**BASE, "type": "theory", "windows": ""}, 7)
    assert why == "" and parsed["windows"] == [] and parsed["label"] is None


def test_published_guard_refuses_without_flag(migrated, tmp_path):
    TimetableVersion.objects.create(semester="IMP-TEST", department="IMP", state="published")
    path = _csv(tmp_path, [_row(room_id="IMP-G1")])
    with pytest.raises(CommandError, match="published version exists"):
        _run(path, "--confirm")
    assert not Room.objects.filter(code="IMP-G1").exists()  # refusal: zero writes
    _run(path, "--confirm", "--allow-published")  # explicit opt-in writes
    assert Room.objects.filter(code="IMP-G1").exists()
