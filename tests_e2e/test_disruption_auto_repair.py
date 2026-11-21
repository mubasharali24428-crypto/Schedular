"""B1 — the disruption auto-repair pipeline.

One call turns "Prof One is out Monday" into a repair draft with qualified,
free substitutes chosen mechanically (fewest same-day blocks first, then name
order), an audit row, and an inbox receipt for the acting user. Blocks nobody
can cover come back as `uncovered` — reported, never silent. The endpoint
shares the publish gate: a service or view in this file never publishes.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from scheduler import services
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment, DisruptionEvent
from scheduler.models_audit import AuditLog
from scheduler.models_notify import Notification
from scheduler.models_power import TeacherSkill
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "B1-"
DEPT = PREFIX + "DEPT"


def _user(username, name, role):
    user = User.objects.create_user(username, password="x")
    if role in ("admin", "hod"):  # role_of reads Django groups, not AppUser.role
        from django.contrib.auth.models import Group
        user.groups.add(Group.objects.get_or_create(name=role)[0])
    user.is_staff = role == "admin"
    user.save()
    AppUser.objects.create(name=name, role=role, user=user, department=DEPT)
    return user


def _seed_world():
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Room.objects.get_or_create(code=PREFIX + "SNUG", defaults={
        "capacity": 30, "type": "theory", "home_dept": DEPT})
    for code in (PREFIX + "A", PREFIX + "B", PREFIX + "C"):
        Section.objects.get_or_create(code=code, semester=PREFIX + "SEM",
                                      defaults={"department": DEPT})
    for code, course, teacher, section in (
            (PREFIX + "S1", PREFIX + "Algebra", "Prof One", PREFIX + "A"),
            (PREFIX + "S2", PREFIX + "Physics", "Prof Two", PREFIX + "B"),
            (PREFIX + "S3", PREFIX + "Chem", "Prof Three", PREFIX + "C")):
        Session.objects.get_or_create(code=code, defaults={
            "course": course, "duration_min": 60, "combined_strength": 20,
            "section_ids": [section], "teacher": teacher, "dept": DEPT})


def _published_world() -> TimetableVersion:
    _seed_world()
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                              department=DEPT, state="draft")
    for session_id, day, start, room in (
            (PREFIX + "S1", 0, "09:00", PREFIX + "HALL"),
            (PREFIX + "S2", 0, "10:00", PREFIX + "HALL"),
            (PREFIX + "S3", 1, "09:00", PREFIX + "HALL")):
        Assignment.objects.create(version=version, session_id=session_id, day=day,
                                  start=start, end=f"{int(start[:2]) + 1:02d}{start[2:]}",
                                  room_id=room)
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    version.refresh_from_db()
    return version


def _absent_events():
    return [{"kind": "instructor_absent", "teacher": "Prof One", "day": 0,
             "allow_day_move": False}]


# --- service contracts ---------------------------------------------------------

def test_auto_repair_assigns_qualified_free_substitute_and_mints_draft():
    version = _published_world()
    TeacherSkill.objects.get_or_create(teacher="Prof Two", course=PREFIX + "Algebra")
    acting = _user(PREFIX + "hod", "Dept HOD", "hod")

    result = services.disruption_auto_repair(acting, _absent_events(), department=DEPT)

    draft = result["draft"]
    assert draft.state == "draft"
    assert draft.semester == version.semester and draft.department == DEPT
    assert result["substitutes"] == {PREFIX + "S1": "Prof Two"}
    assert result["uncovered"] == []
    covered = draft.assignments.filter(session_id=PREFIX + "S1").first()
    assert covered.substitute_teacher == "Prof Two"
    assert covered.day == 0 and covered.start == "09:00"  # covered in place

    assert DisruptionEvent.objects.filter(version=draft, event_type="teacher_absent").exists()
    assert AuditLog.objects.filter(action="disruption_auto_repair",
                                   entity_id=str(draft.pk)).exists()
    receipt = Notification.objects.filter(user=acting, event_type="repair").first()
    assert receipt is not None and "Auto-repair" in receipt.title
    # The published snapshot was never touched (D2).
    version.refresh_from_db()
    assert version.state == "published"


def test_auto_repair_reports_uncovered_blocks_instead_of_guessing():
    _published_world()
    acting = _user(PREFIX + "hod2", "Dept HOD", "hod")  # no TeacherSkill rows at all

    result = services.disruption_auto_repair(acting, _absent_events(), department=DEPT)

    assert result["substitutes"] == {}
    assert [row["session_id"] for row in result["uncovered"]] == [PREFIX + "S1"]
    assert result["uncovered"][0]["course"] == PREFIX + "Algebra"
    assert result["uncovered"][0]["start"] == "09:00"


def test_auto_repair_choice_is_deterministic_and_load_balanced():
    _published_world()
    # Two qualified, free candidates with equal Monday load (neither teaches
    # Monday — Prof Two does, via S2), so name order decides, on every run.
    TeacherSkill.objects.get_or_create(teacher="Prof Three", course=PREFIX + "Algebra")
    TeacherSkill.objects.get_or_create(teacher="Prof Four", course=PREFIX + "Algebra")
    acting = _user(PREFIX + "hod3", "Dept HOD", "hod")

    first = services.disruption_auto_repair(acting, _absent_events(), department=DEPT)
    second = services.disruption_auto_repair(
        _user(PREFIX + "hod4", "Dept HOD", "hod"), _absent_events(), department=DEPT)
    assert first["substitutes"] == {PREFIX + "S1": "Prof Four"}
    assert second["substitutes"] == {PREFIX + "S1": "Prof Four"}


def test_auto_repair_load_tiebreak_prefers_the_lighter_day():
    _published_world()
    TeacherSkill.objects.get_or_create(teacher="Prof Two", course=PREFIX + "Algebra")
    TeacherSkill.objects.get_or_create(teacher="Prof Three", course=PREFIX + "Algebra")
    # Prof Two already teaches Monday 10:00 (S2); Prof Three's block is Tuesday.
    acting = _user(PREFIX + "hod5", "Dept HOD", "hod")

    result = services.disruption_auto_repair(acting, _absent_events(), department=DEPT)
    # Both are free at 09:00; the same-day load tiebreak picks Prof Three.
    assert result["substitutes"] == {PREFIX + "S1": "Prof Three"}


# --- the endpoint --------------------------------------------------------------

def _client_as(user):
    client = Client()
    client.force_login(user)
    return client


def test_get_is_refused():
    _published_world()
    hod = _user(PREFIX + "hod6", "Dept HOD", "hod")
    assert _client_as(hod).get(reverse("ui:reschedule_auto_apply")).status_code == 405


def test_teacher_role_is_refused():
    _published_world()
    teacher = _user(PREFIX + "teach", "Prof One", "teacher")
    response = _client_as(teacher).post(reverse("ui:reschedule_auto_apply"),
                                        {"kind": "instructor_absent", "teacher": "Prof One", "day": "0"})
    assert response.status_code == 403
    assert TimetableVersion.objects.filter(state="draft").count() == 0


def test_hod_post_mints_the_draft_and_redirects_to_publish():
    _published_world()
    TeacherSkill.objects.get_or_create(teacher="Prof Two", course=PREFIX + "Algebra")
    hod = _user(PREFIX + "hod7", "Dept HOD", "hod")

    response = _client_as(hod).post(reverse("ui:reschedule_auto_apply"),
                                    {"kind": "instructor_absent", "teacher": "Prof One", "day": "0"})
    assert response.status_code == 302
    assert response.url == reverse("ui:publish_page")
    draft = TimetableVersion.objects.filter(state="draft").get()
    assert draft.assignments.filter(session_id=PREFIX + "S1",
                                    substitute_teacher="Prof Two").exists()


def test_unresolvable_department_is_refused_like_apply():
    _published_world()
    outsider = User.objects.create_user(PREFIX + "ghost", password="x")
    AppUser.objects.create(name="Ghost", role="hod", user=outsider, department="")
    response = _client_as(outsider).post(reverse("ui:reschedule_auto_apply"),
                                         {"kind": "instructor_absent", "teacher": "Prof One", "day": "0"})
    assert response.status_code == 403
