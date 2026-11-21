"""Fixture tests: the Fall 2026 datasets and the seed_fall_2026 command.

Two halves, on purpose:

* **pure** — `fall2026_fixture` dicts straight into `scheduler.recurrence`:
  the datasets' conflict math is pinned here (main = clean, conflict = exactly
  the advertised breakage). No database, so these can never drift from what
  /schedule/ computes.
* **DB** — the command: row shapes, idempotency, reset isolation, production
  guard, password handling and the student-login wiring.
"""
from __future__ import annotations

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from scheduler import fall2026_fixture as fx
from scheduler.models import Room, Session, Student, StudentEnrollment
from scheduler.models_recurrence import MeetingException, RecurringMeeting, Term, TermEvent
from scheduler.models_section import Section
from scheduler.models_version import AppUser
from scheduler.recurrence import build_report

User = get_user_model()


def _report(inputs):
    return build_report(inputs["term"], inputs["meetings"], inputs["exceptions"],
                        inputs["closures"], sessions=inputs["sessions"],
                        rooms=inputs["rooms"], enrollments=inputs["enrollments"])


# --- pure: dataset conflict math ---------------------------------------------

def test_main_dataset_is_completely_clean():
    report = _report(fx.main_engine_inputs())
    assert report["counts"] == {"meetings": 9, "occurrences": 144, "cancelled": 1,
                                "moved": 1, "room_conflicts": 0, "instructor_conflicts": 0,
                                "student_conflicts": 0, "warnings": 0}


def test_main_dataset_exceptions_are_the_advertised_ones():
    report = _report(fx.main_engine_inputs())
    cancelled = [o for o in report["occurrences"] if o["status"] == "cancelled"]
    moved = [o for o in report["occurrences"] if o["status"] == "moved"]
    assert [(o["meeting_id"], o["date"]) for o in cancelled] == [("meet-cs101-lecture", "2026-10-12")]
    assert [(o["meeting_id"], o["date"], o["room_id"]) for o in moved] == \
        [("meet-eng150-lab", "2026-10-21", "lab-computing-2")]
    assert "Instructor unavailable" in cancelled[0]["reason"]


def test_main_dataset_closure_empties_thanksgiving_week():
    report = _report(fx.main_engine_inputs())
    week = [o for o in report["occurrences"] if "2026-11-23" <= o["date"] <= "2026-11-27"]
    assert week == []


def test_conflict_dataset_has_exactly_the_demo_conflicts():
    report = _report(fx.conflict_engine_inputs())
    assert report["counts"] == {"meetings": 3, "occurrences": 3, "cancelled": 0,
                                "moved": 0, "room_conflicts": 1, "instructor_conflicts": 1,
                                "student_conflicts": 1, "warnings": 1}
    assert {p["detail"] for p in report["conflicts"]["room"]} == {"room room-science-101"}
    assert {p["detail"] for p in report["conflicts"]["instructor"]} == {"instructor Jordan Lee"}
    assert {p["detail"] for p in report["conflicts"]["student"]} == {"student ERP-2026-1001"}
    assert report["warnings"][0]["kind"] == "capacity"
    assert (report["warnings"][0]["strength"], report["warnings"][0]["capacity"]) == (66, 60)
    assert all(o["date"] == "2026-09-21" for o in report["occurrences"])


# --- DB: the command ---------------------------------------------------------

@pytest.mark.django_db
def test_seed_creates_the_expected_rows():
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    assert Term.objects.filter(code="fall-2026").count() == 1
    assert Room.objects.filter(code__in=fx.ROOM_CODES).count() == 6
    assert Session.objects.filter(code__in=fx.MAIN_SESSION_CODES).count() == 10
    assert RecurringMeeting.objects.filter(term__code="fall-2026").count() == 9
    assert MeetingException.objects.filter(meeting__term__code="fall-2026").count() == 2
    assert TermEvent.objects.filter(term__code="fall-2026").count() == 3
    assert Section.objects.filter(semester="2026-FALL", code__in=
                                  [s["section"] for s in fx.MAIN_SESSIONS]).count() == 6
    assert Student.objects.filter(erp_id__in=[s["erp_id"] for s in fx.STUDENTS]).count() == 2
    assert StudentEnrollment.objects.filter(session__code__in=fx.MAIN_SESSION_CODES).count() == 9
    assert AppUser.objects.filter(name__in=[u["name"] for u in fx.APP_USERS]).count() == 6
    assert User.objects.filter(username__in=fx.AUTH_USERNAMES).count() == 5
    room = Room.objects.get(code="room-science-101")
    assert room.name == "Science Building 101"
    assert room.features == ["projector", "whiteboard", "lectern mic"]
    meeting = RecurringMeeting.objects.get(code="meet-cs101-lecture")
    assert meeting.days == [0, 2] and meeting.start == "09:00"
    assert meeting.session.code == "class-cs101" and meeting.room.code == "room-science-101"


@pytest.mark.django_db
def test_seed_is_idempotent():
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    assert RecurringMeeting.objects.count() == 9
    assert Session.objects.filter(code__in=fx.MAIN_SESSION_CODES).count() == 10
    assert StudentEnrollment.objects.filter(session__code__in=fx.MAIN_SESSION_CODES).count() == 9
    assert User.objects.filter(username__in=fx.AUTH_USERNAMES).count() == 5
    assert AppUser.objects.filter(erp_id__startswith="instructor-").count() == 3


@pytest.mark.django_db
def test_reset_touches_only_fixture_rows():
    Room.objects.create(code="PILOT-R1", capacity=30, type="theory", home_dept="CSE")
    Session.objects.create(code="PILOT-S1", course="Pilot course", duration_min=60,
                           section_ids=["PILOT"], combined_strength=10)
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    call_command("seed_fall_2026", "--reset", "--allow-production", verbosity=0)
    assert Room.objects.filter(code="PILOT-R1").exists()
    assert Session.objects.filter(code="PILOT-S1").exists()
    assert Term.objects.filter(code="fall-2026").count() == 1
    assert RecurringMeeting.objects.filter(term__code="fall-2026").count() == 9


@pytest.mark.django_db
def test_resetting_main_keeps_rooms_the_conflict_term_still_uses():
    call_command("seed_fall_2026", "--dataset", "conflict", "--allow-production", verbosity=0)
    call_command("seed_fall_2026", "--reset", "--allow-production", verbosity=0)  # reset main, conflicts present
    assert RecurringMeeting.objects.get(code="meet-conf-a").room.code == "room-science-101"
    assert Term.objects.filter(code="fall-2026-conflict").exists()


@pytest.mark.django_db
def test_reset_conflict_replaces_it_and_leaves_main_untouched():
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    call_command("seed_fall_2026", "--dataset", "conflict", "--allow-production", verbosity=0)
    old_pk = Term.objects.get(code="fall-2026-conflict").pk
    call_command("seed_fall_2026", "--dataset", "conflict", "--reset", "--allow-production",
                 verbosity=0)
    fresh = Term.objects.get(code="fall-2026-conflict")
    assert fresh.pk != old_pk  # deleted and re-created, not left in place
    assert RecurringMeeting.objects.filter(term=fresh).count() == 3
    assert Term.objects.filter(code="fall-2026").exists()
    assert RecurringMeeting.objects.filter(term__code="fall-2026").count() == 9
    assert Session.objects.filter(code__in=fx.MAIN_SESSION_CODES).count() == 10
    assert StudentEnrollment.objects.filter(student__erp_id="ERP-2026-1001").count() == 7


@pytest.mark.django_db
@override_settings(DEBUG=False)
def test_production_guard_refuses_unless_opted_in():
    # pytest-django's setup_test_environment() forces DEBUG off for every test,
    # so the guard is exercised here exactly as it runs against a prod DB.
    with pytest.raises(CommandError, match="DEBUG is off"):
        call_command("seed_fall_2026", verbosity=0)
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    assert Term.objects.filter(code="fall-2026").exists()


@pytest.mark.django_db
@override_settings(DEBUG=True)
def test_debug_on_needs_no_override_flag():
    call_command("seed_fall_2026", verbosity=0)
    assert Term.objects.filter(code="fall-2026").exists()


@pytest.mark.django_db
def test_password_env_controls_login_usability(monkeypatch):
    monkeypatch.setenv("SCHED_FIXTURE_PASSWORD", "demo-fixture-pw")
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    jordan = User.objects.get(username="user-jordan-lee")
    assert jordan.check_password("demo-fixture-pw")
    assert User.objects.get(username="user-alex-morgan").is_superuser


@pytest.mark.django_db
def test_users_stay_unusable_without_password_env(monkeypatch):
    monkeypatch.delenv("SCHED_FIXTURE_PASSWORD", raising=False)
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    assert not User.objects.get(username="user-taylor-kim").has_usable_password()


@pytest.mark.django_db
def test_student_accounts_link_to_their_student_rows():
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    taylor_user = User.objects.get(username="user-taylor-kim")
    taylor = Student.objects.get(erp_id="ERP-2026-1001")
    casey = Student.objects.get(erp_id="ERP-2026-1002")
    profile = AppUser.for_user(taylor_user)
    assert profile.erp_id == taylor.erp_id
    assert AppUser.can_view_student(taylor_user, taylor) is True
    assert AppUser.can_view_student(taylor_user, casey) is False


@pytest.mark.django_db
def test_conflict_dataset_enrollments_attach_to_taylor():
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    call_command("seed_fall_2026", "--dataset", "conflict", "--allow-production", verbosity=0)
    taylor = Student.objects.get(erp_id="ERP-2026-1001")
    assert StudentEnrollment.objects.filter(student=taylor).count() == 7  # 5 main + 2 conflict
    assert StudentEnrollment.objects.filter(
        student=taylor, session__code__in=fx.CONFLICT_SESSION_CODES).count() == 2
