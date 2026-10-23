"""P15 — import_sessions: dry-run shape, confirm writes + idempotence, rejects, section/probe guards."""
from __future__ import annotations

from io import StringIO

import pytest

from django.core.management import CommandError, call_command

from scheduler.management.commands.import_sessions import validate_row
from scheduler.models import Room, Session
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion

BASE = {"session_id": "IMS-S1", "course": "CS101", "duration_min": "90", "teacher": "t-rao",
        "section_ids": "IMS-A1;IMS-A2", "combined_strength": "60", "is_merged": "false",
        "required_room_type": "", "windows_group": ""}
COLS = ["session_id", "course", "duration_min", "teacher", "section_ids",
        "combined_strength", "is_merged", "required_room_type", "windows_group"]


pytestmark = pytest.mark.django_db


@pytest.fixture
def migrated(db):
    """Nothing to migrate: pytest-django's `db` builds the schema and rolls the
    test back, so the prefix-filter delete that used to sit here is redundant."""


def _csv(tmp_path, rows):
    p = tmp_path / "sessions.csv"
    p.write_text(",".join(COLS) + "\n" + "".join(r + "\n" for r in rows))
    return str(p)


def _row(**kw):
    return ",".join({**BASE, **kw}[c] for c in COLS)


def _run(*args):
    out = StringIO()
    call_command("import_sessions", *args, stdout=out)
    return out.getvalue()


def test_dry_run_reports_and_writes_nothing(migrated, tmp_path):
    before = (Session.objects.count(), Section.objects.count())
    text = _run(_csv(tmp_path, [_row(), _row(session_id="IMS-BAD", duration_min="45")]))
    assert "OK row 2 (IMS-S1): 90min IMS-A1;IMS-A2 teacher=t-rao" in text
    assert "REJECT row 3 (IMS-BAD): bad duration_min '45'" in text
    assert "1 ok, 1 rejected of 2 rows" in text and "zero writes" in text
    assert "1 distinct teachers: t-rao" in text
    assert (Session.objects.count(), Section.objects.count()) == before  # dry-run: zero writes


def test_merged_session_above_largest_room_warns(migrated, tmp_path):
    Room.objects.create(code="CAP-T1", capacity=60, type="theory", home_dept="CSE")
    text = _run(_csv(tmp_path, [_row(is_merged="true", required_room_type="theory")]))
    assert "WARN row 2 (IMS-S1): needs 66 seats (60 + 10% merge buffer)" in text
    assert "largest theory room holds 60" in text
    assert "1 ok, 0 rejected" in text and "1 capacity warning(s)" in text


def test_capacity_warning_is_silent_when_a_room_fits_or_none_imported(migrated, tmp_path):
    path = _csv(tmp_path, [_row(is_merged="true", required_room_type="lab")])
    assert "capacity warning(s)" in _run(path)  # no rooms yet: cannot judge, no WARN
    assert "WARN" not in _run(path)
    Room.objects.create(code="CAP-L1", capacity=66, type="lab", home_dept="CSE")
    assert "WARN" not in _run(path)  # 66 seats exactly fits the 10% buffer
    text = _run(_csv(tmp_path, [_row(is_merged="false", required_room_type="lab",
                                     combined_strength="67")]))
    assert "WARN row 2 (IMS-S1): needs 67 seats (67)" in text  # non-merged stays exact


def test_confirm_writes_and_rerun_idempotent(migrated, tmp_path):
    path = _csv(tmp_path, [_row(), _row(session_id="IMS-S2", teacher="t-iyer",
                                        section_ids="IMS-B1", is_merged="true",
                                        required_room_type="lab", windows_group="MOCK:seniors")])
    text = _run(path, "--confirm", "--allow-published")
    assert "wrote 2 sessions, skipped 0 rejected" in text
    assert "2 distinct teachers: t-iyer, t-rao" in text
    row = Session.objects.get(code="IMS-S2")
    assert (row.course, row.duration_min, row.teacher, row.section_ids,
            row.combined_strength, row.is_merged) == ("CS101", 90, "t-iyer", ["IMS-B1"], 60, True)
    assert (row.required_room_type, row.windows_group) == ("lab", "MOCK:seniors")
    assert Section.objects.filter(code__in=["IMS-A1", "IMS-A2", "IMS-B1"]).count() == 3
    counts = (Session.objects.filter(code__startswith="IMS-").count(),
              Section.objects.filter(code__startswith="IMS-").count())
    _run(path, "--confirm", "--allow-published")  # re-run: same state, no dupes
    assert (Session.objects.filter(code__startswith="IMS-").count(),
            Section.objects.filter(code__startswith="IMS-").count()) == counts


@pytest.mark.parametrize("field,reason", [
    ({"session_id": ""}, "session_id"), ({"course": ""}, "course"), ({"teacher": ""}, "teacher"),
    ({"duration_min": "45"}, "duration_min"), ({"duration_min": "200"}, "duration_min"),
    ({"duration_min": "75"}, "duration_min"), ({"duration_min": "abc"}, "duration_min"),
    ({"section_ids": ""}, "section_ids"), ({"section_ids": " ; "}, "section_ids"),
    ({"combined_strength": "0"}, "combined_strength"), ({"combined_strength": "x"}, "combined_strength"),
    ({"is_merged": "yes"}, "is_merged"), ({"is_merged": ""}, "is_merged"),
    ({"required_room_type": "Theory"}, "required_room_type"),
    ({"required_room_type": "studio"}, "required_room_type"),
    ({"windows_group": "evening"}, "windows_group"),
    ({"windows_group": "mock:seniors"}, "windows_group"),  # verbatim prefix, like import_rooms
])
def test_reject_matrix(migrated, field, reason):
    parsed, why = validate_row({**BASE, **field}, 7)
    assert parsed is None and reason in why  # every reject carries a non-empty reason


def test_official_newgroup_accepted(migrated, tmp_path):
    parsed, why = validate_row({**BASE, "windows_group": "OFFICIAL:newgroup"}, 7)
    assert parsed and not why and parsed["windows_group"] == "OFFICIAL:newgroup"
    text = _run(_csv(tmp_path, [_row(session_id="IMS-O1", section_ids="IMS-O1",
                                     windows_group="OFFICIAL:newgroup")]))
    assert "OK row 2 (IMS-O1)" in text  # dry-run: accepted, zero writes


def test_sections_created_only_on_confirm(migrated, tmp_path):
    path = _csv(tmp_path, [_row(session_id="IMS-S9", section_ids="IMS-Z9")])
    _run(path)  # dry-run: section row must not exist
    assert not Section.objects.filter(code="IMS-Z9").exists()
    _run(path, "--confirm", "--allow-published", "--semester", "IMS-SEM", "--department", "IMS-DEPT")
    got = Section.objects.get(code="IMS-Z9")
    assert (got.semester, got.department) == ("IMS-SEM", "IMS-DEPT")


def test_published_guard_refuses_without_flag(migrated, tmp_path):
    TimetableVersion.objects.create(semester="IMS-TEST", department="IMS", state="published")
    path = _csv(tmp_path, [_row(session_id="IMS-G1", section_ids="IMS-G1")])
    with pytest.raises(CommandError, match="published version exists"):
        _run(path, "--confirm")
    assert not Session.objects.filter(code="IMS-G1").exists()  # refusal: zero writes
    assert not Section.objects.filter(code="IMS-G1").exists()
    _run(path, "--confirm", "--allow-published")  # explicit opt-in writes
    assert Session.objects.filter(code="IMS-G1").exists()
    assert Section.objects.get(code="IMS-G1").semester == "import"  # defaults, not flags
