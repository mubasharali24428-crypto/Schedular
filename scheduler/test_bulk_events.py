"""P38 — bulk teacher-absence: N teachers absent -> one preview / one apply."""
import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402
from scheduler.models import Session  # noqa: E402
from scheduler.models_assignments import DisruptionEvent  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402
from scheduler.reschedule_api import apply, preview  # noqa: E402

T1, T2, DAY = "t-bulk-1", "t-bulk-2", 0

def _singles():
    return [{"kind": "instructor_absent", "teacher": t, "day": DAY, "allow_day_move": True}
            for t in (T1, T2)]

@pytest.fixture(scope="module")
def bulk_setup():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    orig = {s.code: s.teacher for s in Session.objects.all()}
    for code, teacher in (("S1", T1), ("S2", T2)):
        Session.objects.filter(code=code).update(teacher=teacher)
    drafts_before = set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True))
    yield
    for code, teacher in orig.items():  # restore: seed never writes Session.teacher
        Session.objects.filter(code=code).update(teacher=teacher)
    TimetableVersion.objects.filter(state="draft").exclude(id__in=drafts_before).delete()

def test_preview_combines_without_writing(bulk_setup):
    drafts, events = TimetableVersion.objects.count(), DisruptionEvent.objects.count()
    plan = preview(_singles())
    assert (TimetableVersion.objects.count(), DisruptionEvent.objects.count()) == (drafts, events)
    assert {c["session_id"] for c in plan["changes"]} == {"S1", "S2"}

def test_apply_writes_one_draft_one_bulk_row(bulk_setup):
    draft, _ = apply(_singles(), created_by="p38")
    (row,) = list(DisruptionEvent.objects.filter(version=draft))
    assert row.event_type == "teacher_absent_bulk"
    assert row.scope == {"teacher_ids": [T1, T2]}
    assert {"S1", "S2"} <= set(row.affected_sessions)

def test_bulk_order_independent(bulk_setup):
    base = preview(_singles())
    assert preview(list(reversed(_singles())))["changes"] == base["changes"]

def test_single_teacher_path_unchanged(bulk_setup):
    draft, _ = apply(_singles()[:1], created_by="p38")
    (row,) = list(DisruptionEvent.objects.filter(version=draft))
    assert row.event_type == "teacher_absent"
    assert row.scope == {"teacher_ids": [T1]}
