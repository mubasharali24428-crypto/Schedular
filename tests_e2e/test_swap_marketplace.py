"""Council F3 — the swap marketplace: qualified, free counterparties for a
teacher's published block, discovered read-only, requested through the
existing two-party swap flow. The service never creates a ChangeRequest;
golden tests pin qualification gating (both directions), two-sided free-ness,
self-exclusion, and the empty-matrix precedent.
"""
from __future__ import annotations

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from scheduler import services
from scheduler.models import ChangeRequest, Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_notify import Notification
from scheduler.models_power import TeacherSkill
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "F3-"
DEPT = PREFIX + "DEPT"


def _user(username, name):
    from django.contrib.auth.models import User
    user = User.objects.create_user(username, password="x")
    AppUser.objects.create(name=name, role="teacher", user=user, department=DEPT)
    return user


def _seed_world():
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Room.objects.get_or_create(code=PREFIX + "SNUG", defaults={
        "capacity": 30, "type": "theory", "home_dept": DEPT})
    for code in (PREFIX + "A", PREFIX + "B", PREFIX + "C", PREFIX + "D", PREFIX + "E",
                 PREFIX + "F"):
        Section.objects.get_or_create(code=code, semester=PREFIX + "SEM",
                                      defaults={"department": DEPT})
    for code, course, teacher, section in (
            (PREFIX + "S1", "F3 Algebra", "Prof One", PREFIX + "A"),
            (PREFIX + "S2", "F3 Physics", "Prof Two", PREFIX + "B"),
            (PREFIX + "S3", "F3 Chem", "Prof Three", PREFIX + "C"),
            (PREFIX + "S4", "F3 Stats", "Prof Four", PREFIX + "D"),
            (PREFIX + "S6", "F3 Logic", "Prof One", PREFIX + "E"),
            (PREFIX + "S7", "F3 Astro", "Prof Two", PREFIX + "F")):
        Session.objects.get_or_create(code=code, defaults={
            "course": course, "duration_min": 60, "combined_strength": 20,
            "section_ids": [section], "teacher": teacher, "dept": DEPT})


def _published_world(extra_rows=(), tag="") -> TimetableVersion:
    _seed_world()
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM" + tag,
                                              department=DEPT + tag, state="draft")
    for session_id, day, start, room in (
            (PREFIX + "S1", 0, "09:00", PREFIX + "HALL"),
            (PREFIX + "S2", 0, "10:00", PREFIX + "SNUG"),
            (PREFIX + "S3", 1, "09:00", PREFIX + "HALL"),
            (PREFIX + "S4", 0, "09:00", PREFIX + "SNUG"),
            *extra_rows):
        Assignment.objects.create(version=version, session_id=session_id, day=day,
                                  start=start, end=f"{int(start[:2]) + 1:02d}{start[2:]}",
                                  room_id=room)
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    version.refresh_from_db()
    return version


def _skills():
    # Both directions must pass: Prof Two knows Algebra, Prof One knows Physics.
    TeacherSkill.objects.get_or_create(teacher="Prof Two", course="F3 Algebra")
    TeacherSkill.objects.get_or_create(teacher="Prof One", course="F3 Physics")


# --- service contracts ---------------------------------------------------------

def test_golden_only_qualified_and_free_counterparty():
    _published_world()
    _skills()
    me = _user("f3-one", "Prof One")
    data = services.swap_candidates(me, PREFIX + "S1")
    assert data["block"]["teacher"] == "Prof One"
    assert data["block"]["duration"] == 60
    assert data["skills_checked"] is True
    assert [c["teacher"] for c in data["candidates"]] == ["Prof Two"]
    card = data["candidates"][0]
    assert (card["session_id"], card["course"], card["day_name"], card["start"]) == \
        (PREFIX + "S2", "F3 Physics", "Mon", "10:00")
    assert card["same_day"] is True


def test_unqualified_either_direction_excluded():
    _published_world()
    _skills()
    TeacherSkill.objects.filter(teacher="Prof One").delete()  # I cannot take Physics
    me = _user("f3-one", "Prof One")
    data = services.swap_candidates(me, PREFIX + "S1")
    assert data["candidates"] == []


def test_empty_matrix_skips_qualification():
    _published_world()
    me = _user("f3-one", "Prof One")
    data = services.swap_candidates(me, PREFIX + "S1")
    assert data["skills_checked"] is False
    # Prof Two (free) and Prof Three (free, Tue 09:00) both qualify; Prof Four
    # teaches at my slot time and stays out. Same-day sorts first.
    assert [c["teacher"] for c in data["candidates"]] == ["Prof Two", "Prof Three"]
    assert data["candidates"][1]["same_day"] is False


def test_busy_either_side_excluded():
    _skills()
    # Counterpart side: Prof Two also teaches at my slot (row seeded pre-publish —
    # published snapshots are immutable at the model layer).
    _published_world(extra_rows=[(PREFIX + "S7", 0, "09:00", PREFIX + "SNUG")],
                               tag="-a")
    me = _user("f3-one", "Prof One")
    assert [c["teacher"] for c in services.swap_candidates(me, PREFIX + "S1")["candidates"]] == []
    # My side: Prof One holds a second block at Prof Three's slot (Tue 09:00).
    _published_world(extra_rows=[(PREFIX + "S6", 1, "09:00", PREFIX + "HALL")],
                               tag="-b")
    data = services.swap_candidates(me, PREFIX + "S1")
    assert [c["teacher"] for c in data["candidates"]] == ["Prof Two"]


def test_refusals_verbatim():
    _published_world()
    _skills()
    stranger = _user("f3-stranger", "Prof Nobody")
    with pytest.raises(services.DomainError) as err:
        services.swap_candidates(stranger, PREFIX + "S1")
    assert err.value.errors == ["that block is not yours on the published timetable"]
    # Anonymous: no linked account at all (own_names falls back to the auth
    # username for any authenticated login, so this is the empty case).
    from django.contrib.auth.models import AnonymousUser
    with pytest.raises(services.DomainError) as err:
        services.swap_candidates(AnonymousUser(), PREFIX + "S1")
    assert err.value.errors == ["no teacher account is linked to this login"]


def test_service_is_pure_read_and_deterministic():
    _published_world()
    _skills()
    me = _user("f3-one", "Prof One")
    audits_before = AuditLog.objects.count()
    with CaptureQueriesContext(connection) as ctx:
        first = services.swap_candidates(me, PREFIX + "S1")
    mutating = [q["sql"] for q in ctx.captured_queries
                if q["sql"].upper().startswith(("INSERT", "UPDATE"))]
    assert mutating == []
    assert AuditLog.objects.count() == audits_before
    assert services.swap_candidates(me, PREFIX + "S1") == first


# --- the HTTP face -------------------------------------------------------------

def test_panel_renders_and_request_posts_through_existing_flow():
    _published_world()
    _skills()
    me = _user("f3-one", "Prof One")
    _user("f3-two", "Prof Two")  # request_swap requires an active counterpart account
    client = Client()
    client.force_login(me)
    response = client.get(reverse("ui:swap_candidates"), {"session_id": PREFIX + "S1"})
    body = response.content.decode()
    assert "Prof Two" in body and "F3 Physics" in body and "Request swap" in body
    # The prefilled button posts through the existing two-party flow.
    audits_before = AuditLog.objects.count()
    response = client.post(reverse("ui:swap_request"), {
        "teacher": "Prof One", "counterpart": "Prof Two",
        "day": "0", "start": "09:00", "duration": "60",
        "room": PREFIX + "HALL", "note": "marketplace"})
    assert response.status_code == 302
    change = ChangeRequest.objects.get(kind="swap", teacher="Prof One",
                                       counterpart_teacher="Prof Two")
    assert change.proposed_day == 0 and change.proposed_start == "09:00"
    assert change.proposed_duration == 60 and change.proposed_room == PREFIX + "HALL"
    assert AuditLog.objects.count() == audits_before + 1
    counterpart_users = services.users_for_teacher("Prof Two")
    assert Notification.objects.filter(user__in=counterpart_users,
                                       event_type="request_comment").exists()


def test_my_timetable_offers_candidates_and_live_status():
    _published_world()
    _skills()
    me = _user("f3-one", "Prof One")
    other = _user("f3-two", "Prof Two")
    client = Client()
    client.force_login(me)
    services.request_swap(me, teacher="Prof One", counterpart="Prof Two",
                          day=0, start="09:00", duration=60, room=PREFIX + "HALL")
    body = client.get(reverse("ui:my_timetable")).content.decode()
    assert "Find swap candidates" in body and f"session_id={PREFIX}S1" in body
    assert "Your swap proposals" in body and "awaiting counterpart consent" in body
    # The counterpart consents; my status line flips to the queued wording.
    services.consent_swap(other, ChangeRequest.objects.get(kind="swap").pk)
    body = client.get(reverse("ui:my_timetable")).content.decode()
    assert "consented — in the admin queue" in body


def test_my_timetable_rows_carry_their_session_ids():
    _published_world()
    me = _user("f3-one", "Prof One")
    client = Client()
    client.force_login(me)
    body = client.get(reverse("ui:my_timetable")).content.decode()
    assert f"session_id={PREFIX}S1" in body
