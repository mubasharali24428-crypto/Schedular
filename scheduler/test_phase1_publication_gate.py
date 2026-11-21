"""End-to-end coverage for extra-class publication and resource clash gates."""
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.db import IntegrityError
from django.test import Client, override_settings

from scheduler import reschedule_api, services, views_ui
from scheduler.assignments_api import solver_request_from_db
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment, DisruptionEvent
from scheduler.models_publish import PublishEvent
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion
from solver.types import ContractError

pytestmark = pytest.mark.django_db


@pytest.fixture
def world():
    for code in ("GATE-A", "GATE-B", "GATE-C"):
        Room.objects.create(code=code, capacity=60, type="theory", home_dept="CSE")
    for code in ("GATE-SECTION", "GATE-EXTRA-SECTION"):
        Section.objects.create(code=code, semester="GATE", department="CSE")
    Session.objects.create(code="GATE-BASE", course="Original class", duration_min=60,
                           section_ids=["GATE-SECTION"], combined_strength=20,
                           teacher="GATE-TEACHER", dept="CSE")
    published = TimetableVersion.objects.create(semester="GATE", department="CSE")
    Assignment.objects.create(version=published, session_id="GATE-BASE", room_id="GATE-A",
                              day=0, start="09:00", end="10:00")
    published.state = "published"
    published.save(update_fields=["state"])
    client = Client()
    client.force_login(User.objects.create_superuser("gate-admin"))
    return published, client


def extra_form(**changes):
    fields = {
        "kind": "extra_class", "extra_code": "GATE-EXTRA", "extra_course": "Extra class",
        "extra_teacher": "GATE-EXTRA-TEACHER", "extra_duration": "90",
        "extra_strength": "25", "extra_sections": "GATE-EXTRA-SECTION",
        "extra_room_type": "theory",
    }
    fields.update(changes)
    return fields


def snapshot(version):
    return list(version.assignments.order_by("pk").values(
        "session_id", "room_id", "day", "start", "end", "part_index"))


def draft_with_second_class(*, teacher="OTHER-TEACHER", sections=("OTHER-SECTION",),
                            day=0, start="09:00", end="10:00"):
    version = TimetableVersion.objects.create(semester="GATE", department="CSE")
    Assignment.objects.create(version=version, session_id="GATE-BASE", room_id="GATE-A",
                              day=0, start="09:00", end="10:00")
    Session.objects.create(code="GATE-SECOND", course="Second class", duration_min=60,
                           section_ids=list(sections), combined_strength=20,
                           teacher=teacher, dept="CSE")
    Assignment.objects.create(version=version, session_id="GATE-SECOND", room_id="GATE-B",
                              day=day, start=start, end=end)
    return version


def test_extra_class_preview_is_read_only(world):
    published, _ = world
    before = (Session.objects.count(), TimetableVersion.objects.count(),
              Assignment.objects.count(), DisruptionEvent.objects.count())
    plan = reschedule_api.preview(views_ui._events_from_form(extra_form()))
    assert any(row["session_id"] == "GATE-EXTRA" for row in plan["assignments"])
    assert before == (Session.objects.count(), TimetableVersion.objects.count(),
                      Assignment.objects.count(), DisruptionEvent.objects.count())
    assert published.state == "published"


def test_extra_class_form_applies_publishes_and_exports(world):
    original, client = world
    before = snapshot(original)
    assert client.post("/reschedule/apply/", extra_form()).status_code == 302
    draft = TimetableVersion.objects.get(state="draft")
    extra = Session.objects.get(code="GATE-EXTRA")
    assert (extra.course, extra.duration_min, extra.combined_strength, extra.teacher,
            extra.section_ids, extra.required_room_type, extra.dept) == (
        "Extra class", 90, 25, "GATE-EXTRA-TEACHER", ["GATE-EXTRA-SECTION"], "theory", "CSE")
    assert draft.assignments.filter(session_id=extra.code).exists()
    assert draft.disruption_events.get().event_type == "extra_class"
    response = client.get(f"/publish/{draft.pk}/validate/")
    assert response.status_code == 200 and response.context["result"]["hard"] == []
    assert client.post(f"/publish/{draft.pk}/", {
        "expected_updated_at": draft.updated_at.isoformat(), "idempotency_key": "extra-publish",
    }).status_code == 204
    draft.refresh_from_db()
    original.refresh_from_db()
    assert (original.state, draft.state) == ("archived", "published")
    assert snapshot(original) == before
    assert draft.assignments.count() == len(before) + 1
    assert PublishEvent.objects.filter(version=draft).count() == 1
    for path in ("/export/csv/", "/export/ics/", "/export/pdf/"):
        response = client.get(path, {"version": draft.pk})
        assert response.status_code == 200 and extra.code in response.content.decode()
    enhanced = client.get("/export/csv/enhanced/").content.decode()
    assert "Extra class" in enhanced and "GATE-EXTRA-TEACHER" in enhanced
    assert extra.code not in client.get("/export/csv/", {"version": original.pk}).content.decode()
    inputs = {session["id"]: session for session in solver_request_from_db()["sessions"]}
    assert inputs[extra.code]["teacher_id"] == extra.teacher
    row = draft.assignments.get(session_id=extra.code)
    repaired, _ = reschedule_api.apply([{"kind": "room_unavailable", "room": row.room_id, "day": row.day}])
    assert repaired.assignments.filter(session_id=extra.code).exists()
    assert services.validate_draft(repaired)["hard"] == []


@pytest.mark.parametrize("failure", ("snapshot", "history"))
def test_extra_class_apply_rolls_back_the_session_draft_and_history(world, monkeypatch, failure):
    original, _ = world
    before = snapshot(original)
    count = TimetableVersion.objects.count()
    target = "store_assignments" if failure == "snapshot" else "_record_disruption_events"
    monkeypatch.setattr(reschedule_api, target, lambda *args, **kwargs: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        reschedule_api.apply(views_ui._events_from_form(extra_form()))
    assert not Session.objects.filter(code="GATE-EXTRA").exists()
    assert TimetableVersion.objects.count() == count
    assert not DisruptionEvent.objects.exists()
    assert snapshot(original) == before


def test_duplicate_extra_class_code_does_not_overwrite_an_existing_session(world):
    events = views_ui._events_from_form(extra_form(extra_code="GATE-BASE"))
    with pytest.raises(ContractError, match="already exists"):
        reschedule_api.apply(events)
    assert Session.objects.get(code="GATE-BASE").course == "Original class"
    assert not TimetableVersion.objects.filter(state="draft").exists()


def test_extra_class_code_collision_during_save_is_a_clean_atomic_refusal(world):
    with patch.object(Session, "save", side_effect=IntegrityError("duplicate code")):
        with pytest.raises(reschedule_api.RescheduleError, match="already exists"):
            reschedule_api.apply(views_ui._events_from_form(extra_form()))
    assert Session.objects.count() == 1
    assert TimetableVersion.objects.count() == 1


@pytest.mark.parametrize("field,value", (("extra_code", "X" * 33), ("extra_course", "X" * 129)))
def test_extra_class_validates_database_field_limits_before_writing(world, field, value):
    with pytest.raises(reschedule_api.RescheduleError, match="invalid"):
        reschedule_api.apply(views_ui._events_from_form(extra_form(**{field: value})))
    assert Session.objects.count() == 1 and TimetableVersion.objects.count() == 1


@pytest.mark.parametrize("resource", ("teacher", "section"))
@override_settings(SCHED_WEBHOOK_URL="https://erp.example.test/hook", SCHED_WEBHOOK_SECRET="gate")
def test_teacher_and_section_clashes_block_actual_publication(
        world, resource, django_capture_on_commit_callbacks):
    original, client = world
    before = snapshot(original)
    draft = draft_with_second_class(
        teacher="GATE-TEACHER" if resource == "teacher" else "OTHER-TEACHER",
        sections=["GATE-SECTION"] if resource == "section" else ["OTHER-SECTION"])
    report = services.validate_draft(draft)
    assert any(item.startswith(resource + " ") and "double-booked" in item for item in report["hard"])
    assert not any(item.startswith("room ") for item in report["hard"])
    with patch("scheduler.webhooks.post_event") as post:
        with django_capture_on_commit_callbacks(execute=True) as callbacks:
            response = client.post(f"/publish/{draft.pk}/", {
                "expected_updated_at": draft.updated_at.isoformat(),
                "idempotency_key": "clashing-publish",
            })
        assert callbacks == []
        post.assert_not_called()
    assert response.status_code == 302
    draft.refresh_from_db()
    original.refresh_from_db()
    assert draft.state == "draft" and original.state == "published"
    assert snapshot(original) == before and not PublishEvent.objects.exists()


@pytest.mark.parametrize("resource", ("teacher", "section"))
@pytest.mark.parametrize("relation", ("back_to_back", "different_day"))
def test_nonoverlapping_teacher_and_section_bookings_publish(world, resource, relation):
    draft = draft_with_second_class(
        teacher="GATE-TEACHER" if resource == "teacher" else "OTHER-TEACHER",
        sections=["GATE-SECTION"] if resource == "section" else ["OTHER-SECTION"],
        day=1 if relation == "different_day" else 0,
        start="09:00" if relation == "different_day" else "10:00",
        end="10:00" if relation == "different_day" else "11:00")
    assert services.validate_draft(draft)["hard"] == []
    assert services.publish_version(draft.pk)[0].state == "published"


def test_same_session_split_across_days_is_not_a_clash(world):
    draft = TimetableVersion.objects.create(semester="GATE", department="CSE")
    for day in (0, 1):
        Assignment.objects.create(version=draft, session_id="GATE-BASE", room_id="GATE-A",
                                  day=day, start="09:00", end="10:00", part_index=day)
    assert services.validate_draft(draft)["hard"] == []
    assert services.publish_version(draft.pk)[0].state == "published"


def test_effective_substitute_teacher_is_the_resource_checked(world):
    draft = draft_with_second_class(teacher="SUBSTITUTE")
    draft.assignments.filter(session_id="GATE-BASE").update(substitute_teacher="SUBSTITUTE")
    assert any("teacher SUBSTITUTE double-booked" in item
               for item in services.validate_draft(draft)["hard"])
    with pytest.raises(services.DomainError, match="teacher SUBSTITUTE"):
        services.publish_version(draft.pk)


def test_replaced_teacher_is_not_double_counted(world):
    draft = draft_with_second_class(teacher="GATE-TEACHER")
    draft.assignments.filter(session_id="GATE-BASE").update(substitute_teacher="SUBSTITUTE")
    assert services.validate_draft(draft)["hard"] == []


def test_duplicate_section_codes_do_not_double_count_one_class(world):
    draft = draft_with_second_class(sections=["DUPLICATE", "DUPLICATE"])
    assert services.validate_draft(draft)["hard"] == []


def test_overlap_sweep_does_not_lose_longer_enclosing_bookings(world):
    draft = draft_with_second_class(teacher="GATE-TEACHER", start="09:30", end="10:00")
    draft.assignments.filter(session_id="GATE-BASE").update(end="12:00")
    Session.objects.create(code="GATE-THIRD", course="Third", duration_min=60,
                           section_ids=["THIRD"], combined_strength=20, teacher="GATE-TEACHER")
    Assignment.objects.create(version=draft, session_id="GATE-THIRD", room_id="GATE-C",
                              day=0, start="10:30", end="11:00")
    conflicts = [item for item in services.validate_draft(draft)["hard"] if item.startswith("teacher ")]
    assert len(conflicts) == 2
    assert any("10:30-11:00" in item for item in conflicts)


@pytest.mark.parametrize("changes", (
    {"day": 7}, {"start": "25:00"}, {"start": "9:00"}, {"end": "10:60"},
    {"start": "11:00", "end": "10:00"}, {"start": "10:00", "end": "10:00"},
))
def test_invalid_snapshot_slots_cannot_publish(world, changes):
    draft = draft_with_second_class()
    draft.assignments.filter(session_id="GATE-SECOND").update(**changes)
    with pytest.raises(services.DomainError, match="invalid day or time slot"):
        services.publish_version(draft.pk)
    assert not PublishEvent.objects.exists()
