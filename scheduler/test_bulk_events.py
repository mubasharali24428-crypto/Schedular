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

T1, T2 = "t-bulk-1", "t-bulk-2"

def _day_with_two_sessions():
    """A day with >=2 placed sessions + their codes (seed-proof: derived live)."""
    from collections import defaultdict
    from scheduler.reschedule_api import published_version
    by_day = defaultdict(list)
    for a in published_version().assignments.all():
        if a.session_id not in by_day[a.day]:
            by_day[a.day].append(a.session_id)
    day = sorted(d for d, codes in by_day.items() if len(codes) >= 2)[0]
    return day, by_day[day][:2]


def _singles(day):
    return [{"kind": "instructor_absent", "teacher": t, "day": day, "allow_day_move": True}
            for t in (T1, T2)]

@pytest.fixture(scope="module")
def bulk_setup():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    day, (code_a, code_b) = _day_with_two_sessions()
    orig = {s.code: s.teacher for s in Session.objects.all()}
    Session.objects.filter(code=code_a).update(teacher=T1)
    Session.objects.filter(code=code_b).update(teacher=T2)
    drafts_before = set(TimetableVersion.objects.filter(state="draft").values_list("id", flat=True))
    yield day, code_a, code_b
    for code, teacher in orig.items():  # restore: seed never writes Session.teacher
        Session.objects.filter(code=code).update(teacher=teacher)
    TimetableVersion.objects.filter(state="draft").exclude(id__in=drafts_before).delete()

def test_preview_combines_without_writing(bulk_setup):
    day, code_a, code_b = bulk_setup
    drafts, events = TimetableVersion.objects.count(), DisruptionEvent.objects.count()
    plan = preview(_singles(day))
    assert (TimetableVersion.objects.count(), DisruptionEvent.objects.count()) == (drafts, events)
    assert {c["session_id"] for c in plan["changes"]} == {code_a, code_b}

def test_apply_writes_one_draft_one_bulk_row(bulk_setup):
    day, code_a, code_b = bulk_setup
    draft, _ = apply(_singles(day), created_by="p38")
    (row,) = list(DisruptionEvent.objects.filter(version=draft))
    assert row.event_type == "teacher_absent_bulk"
    assert row.scope == {"teacher_ids": [T1, T2]}
    assert {code_a, code_b} <= set(row.affected_sessions)

def test_bulk_order_independent(bulk_setup):
    day, _, _ = bulk_setup
    base = preview(_singles(day))
    assert preview(list(reversed(_singles(day))))["changes"] == base["changes"]

def test_single_teacher_path_unchanged(bulk_setup):
    day, _, _ = bulk_setup
    draft, _ = apply(_singles(day)[:1], created_by="p38")
    (row,) = list(DisruptionEvent.objects.filter(version=draft))
    assert row.event_type == "teacher_absent"
    assert row.scope == {"teacher_ids": [T1]}
