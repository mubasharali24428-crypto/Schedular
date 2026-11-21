"""C1 — the assistant's deterministic explain topic.

"why is <code> …" routes to the F1 explainability sweep over the caller's
newest department draft; a bare "why" never touches the engine; every
refusal (no code, no draft, published-only) is an honest sentence.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client  # noqa: F401 (parity with the other bridge suites)

from scheduler import engine_bridge
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "C1-"
DEPT = PREFIX + "DEPT"


def _world():
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Room.objects.get_or_create(code=PREFIX + "SNUG", defaults={
        "capacity": 30, "type": "theory", "home_dept": DEPT})
    Section.objects.get_or_create(code=PREFIX + "A", semester=PREFIX + "SEM",
                                  defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": PREFIX + "Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One", "dept": DEPT})
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                              department=DEPT, state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    return version


def _admin():
    user = User.objects.create_user(PREFIX + "admin", password="x", is_superuser=True)
    AppUser.objects.create(name="Admin", role="admin", user=user, department="")
    return user


def test_detect_routes_why_plus_code_to_explain():
    assert engine_bridge.detect("why is C1-S1 at 09:00?") == "explain"
    assert engine_bridge.detect("why is the sky blue?") is None
    assert engine_bridge.detect("why is there a clash on C1-S1?") == "explain"


def test_ordinary_chat_without_a_code_stays_chat():
    assert engine_bridge.detect("why did the chicken cross the road?") is None


def test_explain_answer_summarises_the_draft_block():
    _world()
    user = _admin()
    result = engine_bridge.answer(user, f"why is {PREFIX}S1 in {PREFIX}HALL?")
    assert result is not None and result["kind"] == "explain"
    assert f"{PREFIX}S1" in result["summary"]
    assert "Monday" in result["summary"] or "sits" in result["summary"]
    assert result["facts"]["draft"] is not None
    assert result["facts"]["url"].startswith("/drafts/")


def test_no_matching_code_is_honest():
    _world()
    user = _admin()
    result = engine_bridge.answer(user, "why is ZZ-999 placed there?")
    assert result is not None
    assert "No matching session code" in result["summary"]
    assert result["facts"]["matched_session"] is None


def test_no_draft_is_honest():
    _world()
    user = _admin()
    TimetableVersion.objects.all().delete()
    result = engine_bridge.answer(user, f"why is {PREFIX}S1 in {PREFIX}HALL?")
    assert "no draft to explain" in result["summary"]
    assert result["facts"]["draft"] is None


def test_department_scoping_holds():
    _world()
    other = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                            department="OTHER", state="draft")
    Assignment.objects.create(version=other, session_id=PREFIX + "S1", day=2,
                              start="11:00", end="12:00", room_id=PREFIX + "SNUG")
    from django.contrib.auth.models import Group
    user = User.objects.create_user(PREFIX + "hod", password="x")
    user.groups.add(Group.objects.get_or_create(name="hod")[0])
    user.save()
    AppUser.objects.create(name="Scoped HOD", role="hod", user=user, department=DEPT)
    result = engine_bridge.answer(user, f"why is {PREFIX}S1 where it is?")
    # The caller's own department draft, never the OTHER department's.
    assert result["facts"]["draft"] != other.pk
    assert result["facts"]["draft"] is not None
