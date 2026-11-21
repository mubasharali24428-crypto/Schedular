"""Phase 6 — new surface: rollover (6.1), exams (6.2), bookings (6.3),
blackouts (6.4), swaps (6.5), student calendar (6.6), print cards (6.7),
widget feed (6.8), ARIA grid (6.9), write API (6.10).
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from scheduler import services
from scheduler.models import ChangeRequest, Room, Session, Student, StudentEnrollment
from scheduler.models_assignments import Assignment
from scheduler.models_recurrence import Term
from scheduler.models_section import Section
from scheduler.models_surface import Blackout
from scheduler.models_token import ApiToken
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "P6-"
DEPT = PREFIX + "DEPT"


def _admin(username="p6-admin"):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    user.is_staff = True
    user.save()
    return user


def _world():
    """Published S1 (Mon 09-10 HALL, Prof One), S2 (Tue 10-11 SNUG, Prof Two);
    one student enrolled in both."""
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Room.objects.get_or_create(code=PREFIX + "SNUG", defaults={
        "capacity": 30, "type": "theory", "home_dept": DEPT})
    for code in (PREFIX + "A", PREFIX + "B"):
        Section.objects.get_or_create(code=code, semester=PREFIX + "SEM",
                                      defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": "P6 Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One"})
    Session.objects.get_or_create(code=PREFIX + "S2", defaults={
        "course": "P6 Physics", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "B"], "teacher": "Prof Two"})
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT,
                                              state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    Assignment.objects.create(version=version, session_id=PREFIX + "S2", day=1,
                              start="10:00", end="11:00", room_id=PREFIX + "SNUG")
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    student = Student.objects.create(erp_id="ERP-60", roll_number="R60", name="Six",
                                     department=DEPT, semester=PREFIX + "SEM", year=1)
    StudentEnrollment.objects.create(student=student,
                                     section=Section.objects.get(code=PREFIX + "A"),
                                     session=Session.objects.get(code=PREFIX + "S1"))
    StudentEnrollment.objects.create(student=student,
                                     section=Section.objects.get(code=PREFIX + "B"),
                                     session=Session.objects.get(code=PREFIX + "S2"))
    return version, student


# --- 6.1 -------------------------------------------------------------------------

def test_rollover_copies_layout_into_new_draft():
    version, _student = _world()
    draft = services.rollover_term(None, PREFIX + "SEM", DEPT, PREFIX + "SPRING")
    assert draft.state == "draft"
    assert draft.assignments.count() == 2
    assert draft.weights == version.weights and draft.engine == version.engine
    with pytest.raises(services.DomainError, match="no published version"):
        services.rollover_term(None, "never-was", DEPT, "x")


def test_rollover_shifts_term_events():
    version, _student = _world()
    old = Term.objects.create(code=PREFIX + "SEM", name=PREFIX + "SEM",
                              start_date=date(2026, 9, 1), end_date=date(2026, 12, 15))
    new = Term.objects.create(code=PREFIX + "SPRING", name=PREFIX + "SPRING",
                              start_date=date(2027, 1, 15), end_date=date(2027, 5, 15))
    old.events.create(code=PREFIX + "ev1", title="Orientation", kind="event",
                      start_date=date(2026, 9, 3), end_date=date(2026, 9, 3))
    services.rollover_term(None, PREFIX + "SEM", DEPT, PREFIX + "SPRING")
    shifted = new.events.get(code=f"{PREFIX}ev1-r{new.pk}")
    assert shifted.start_date == date(2027, 1, 17)  # +138 days like the terms


# --- 6.2 -------------------------------------------------------------------------

def test_exam_sitting_happy_path():
    _world()
    exam = services.create_exam_sitting(None, code=PREFIX + "MID1", title="Algebra mid",
                                        session_code=PREFIX + "S1", day=0,
                                        start="13:00", end="15:00", room_code=PREFIX + "HALL")
    assert exam.invigilator == "Prof One" and exam.expected_strength == 1


def test_exam_refuses_shared_student_overlap():
    _world()
    services.create_exam_sitting(None, code=PREFIX + "MID1", title="Algebra mid",
                                 session_code=PREFIX + "S1", day=0,
                                 start="13:00", end="15:00", room_code=PREFIX + "HALL")
    # S2 shares the one student with S1 — same slot, different room: refused.
    with pytest.raises(services.DomainError, match="would sit"):
        services.create_exam_sitting(None, code=PREFIX + "MID2", title="Physics mid",
                                     session_code=PREFIX + "S2", day=0,
                                     start="14:00", end="16:00", room_code=PREFIX + "SNUG")
    # Non-overlapping is fine.
    services.create_exam_sitting(None, code=PREFIX + "MID3", title="Physics mid",
                                 session_code=PREFIX + "S2", day=0,
                                 start="16:00", end="18:00", room_code=PREFIX + "SNUG")


def test_exam_refuses_room_and_capacity():
    _world()
    Session.objects.filter(code=PREFIX + "S1").update(combined_strength=45)
    services.create_exam_sitting(None, code=PREFIX + "MID1", title="Algebra mid",
                                 session_code=PREFIX + "S1", day=0,
                                 start="13:00", end="15:00", room_code=PREFIX + "HALL")
    with pytest.raises(services.DomainError, match="already hosts"):
        services.create_exam_sitting(None, code=PREFIX + "MIDX", title="X",
                                     session_code=PREFIX + "S2", day=0,
                                     start="14:00", end="16:00", room_code=PREFIX + "HALL")
    with pytest.raises(services.DomainError, match="seats"):
        services.create_exam_sitting(None, code=PREFIX + "MIDY", title="Y",
                                     session_code=PREFIX + "S1", day=2,
                                     start="09:00", end="11:00", room_code=PREFIX + "SNUG")


# --- 6.3 + 6.4 -------------------------------------------------------------------

def _term():
    return Term.objects.create(code=PREFIX + "T", name=PREFIX + "T",
                               start_date=date(2026, 10, 1), end_date=date(2026, 12, 20))


def test_booking_happy_and_refusals():
    _world()
    term = _term()
    monday = date(2026, 10, 5)  # a Monday
    services.create_booking(None, term=term, title="Seminar", room_code=PREFIX + "SNUG",
                            date=monday, start="14:00", end="16:00")
    # Same room+slot again: refused (already booked).
    with pytest.raises(services.DomainError, match="busy"):
        services.create_booking(None, term=term, title="Again", room_code=PREFIX + "SNUG",
                                date=monday, start="15:00", end="17:00")
    # Published pattern: HALL holds S1 Mon 09:00-10:00 weekly.
    with pytest.raises(services.DomainError, match="busy"):
        services.create_booking(None, term=term, title="Clash", room_code=PREFIX + "HALL",
                                date=monday, start="09:30", end="10:30")


def test_blackout_blocks_booking():
    _world()
    term = _term()
    monday = date(2026, 10, 5)
    services.create_blackout(None, scope_kind="room_type", scope_value="theory",
                             first_date=monday, last_date=monday + timedelta(days=6),
                             reason="maintenance week")
    with pytest.raises(services.DomainError, match="blacked out"):
        services.create_booking(None, term=term, title="Nope", room_code=PREFIX + "SNUG",
                                date=monday, start="14:00", end="16:00")


def test_blackout_scope_matrix():
    _world()
    hall = Room.objects.get(code=PREFIX + "HALL")
    when = date(2026, 10, 6)
    global_bo = Blackout.objects.create(scope_kind="global", scope_value="",
                                        first_date=when, last_date=when)
    dept_bo = Blackout.objects.create(scope_kind="department", scope_value="elsewhere",
                                      first_date=when, last_date=when)
    assert global_bo.covers(hall, when) and not global_bo.covers(hall, when + timedelta(days=1))
    assert not dept_bo.covers(hall, when)
    assert services.blackouts_for(hall, when) == [global_bo]


# --- 6.5 -------------------------------------------------------------------------

def test_swap_two_party_consent_flow():
    _world()
    admin = _admin()
    prof_two = User.objects.create_user("Prof Two", password="x")
    change = services.request_swap(admin, teacher="Prof One", counterpart="Prof Two",
                                   note="swap Mon 9 for Tue 10", day=0, start="09:00",
                                   room=PREFIX + "HALL")
    # Unconsented: hidden from every queue, including admin's.
    assert services.visible_requests(admin) == []
    # Wrong identity cannot consent.
    stranger = User.objects.create_user("stranger", password="x")
    with pytest.raises(services.DomainError, match="only the counterpart"):
        services.consent_swap(stranger, change.pk)
    # The counterpart consents → it enters the queue.
    services.consent_swap(prof_two, change.pk)
    assert services.visible_requests(admin) == [change]
    with pytest.raises(services.DomainError, match="already has"):
        services.consent_swap(prof_two, change.pk)


def test_swap_http_flow():
    _world()
    _admin()
    prof_one = User.objects.create_user("Prof One", password="x")
    prof_two = User.objects.create_user("Prof Two", password="x")
    client = Client()
    client.force_login(prof_one)
    response = client.post(reverse("ui:swap_request"), {
        "teacher": "Prof One", "counterpart": "Prof Two",
        "day": "0", "start": "09:00", "note": "test"}, follow=True)
    assert "must consent" in response.content.decode()
    link = ChangeRequest.objects.get(kind="swap")
    client.force_login(prof_two)
    response = client.post(reverse("ui:swap_consent", args=[link.pk]), follow=True)
    assert "consented" in response.content.decode()
    link.refresh_from_db()
    assert link.counterpart_consent_at is not None


# --- 6.6/6.7 ---------------------------------------------------------------------

def test_student_calendar_view():
    _world()
    _admin()
    student = Student.objects.get(roll_number="R60")
    client = Client()
    client.force_login(User.objects.get(username="p6-admin"))
    response = client.get(reverse("ui:student_calendar", args=[student.pk]))
    body = response.content.decode()
    assert "P6 Algebra" in body and "Weekly pattern" in body


def test_print_card_teacher_and_student():
    _world()
    _admin()
    client = Client()
    client.force_login(User.objects.get(username="p6-admin"))
    teacher_card = client.get(reverse("ui:print_card"), {"teacher": "Prof One"})
    body = teacher_card.content.decode()
    assert "Teaching timetable — Prof One" in body and "P6 Algebra" in body
    # A printed card leaves the building as paper: it must declare its provenance.
    assert "Provenance:" in body
    student = Student.objects.get(roll_number="R60")
    student_card = client.get(reverse("ui:print_card"), {"student": student.pk})
    assert "R60" in student_card.content.decode()
    assert client.get(reverse("ui:print_card")).status_code == 400


# --- 6.8 -------------------------------------------------------------------------

def _freeze_monday(monkeypatch):
    """Pin "now" to Monday 00:30 so the widget feed's next-blocks window is stable.

    `feed_for` drops blocks that already started today, so an unpinned run of
    these two tests passed before 09:00 Monday and failed after it. The fixture
    is a Monday 09:00 block by design; the clock must not decide the result.
    """
    from datetime import datetime

    from django.utils import timezone as dj_timezone

    fixed = dj_timezone.make_aware(datetime(2026, 10, 26, 0, 30))
    monkeypatch.setattr(dj_timezone, "now", lambda: fixed)
    return fixed


def test_widget_feed_tokens(monkeypatch):
    _freeze_monday(monkeypatch)
    _world()
    from scheduler.widget_tokens import feed_for, student_token, teacher_token
    payload = feed_for(teacher_token("Prof One"))
    assert payload["kind"] == "teacher" and payload["key"] == "Prof One"
    assert payload["count"] == 1 and payload["next"][0]["course"] == "P6 Algebra"
    student_payload = feed_for(student_token("R60"))
    assert student_payload["count"] == 2
    assert feed_for("garbage") is None and feed_for("") is None


def test_widget_feed_endpoint():
    _world()
    from scheduler.widget_tokens import teacher_token
    response = Client().get(f"/widget/{teacher_token('Prof One')}.json")
    assert response.status_code == 200
    assert response.json()["kind"] == "teacher"
    assert Client().get("/widget/nope.json").status_code == 404


# --- 6.9 -------------------------------------------------------------------------

def test_weekgrid_has_aria_and_arrow_hooks():
    _world()
    _admin()
    client = Client()
    client.force_login(User.objects.get(username="p6-admin"))
    body = client.get(reverse("ui:timetable_grid")).content.decode()
    assert 'role="grid"' in body and "data-wg-col" in body and "ArrowRight" in body


# --- 6.10 ------------------------------------------------------------------------

def _bearer(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def test_v2_write_endpoints_full_crud():
    _world()
    admin = _admin()
    _row, write_token = ApiToken.generate(label="writer", user=admin, scopes=("read", "write"))
    _r2, read_token = ApiToken.generate(label="reader", scopes=("read",))
    client = Client()

    # read-only token: every write is 403
    assert client.post("/api/v2/sessions", {"course": "x", "duration_min": 60},
                       content_type="application/json", **_bearer(read_token)).status_code == 403

    # create session (teacher set through the update path)
    made = client.post("/api/v2/sessions",
                       {"course": "P6 Chem", "duration_min": 90, "section_ids": [PREFIX + "A"],
                        "combined_strength": 25, "teacher": "Prof One"},
                       content_type="application/json", **_bearer(write_token)).json()
    assert made["code"].startswith("S") and Session.objects.filter(code=made["code"]).exists()

    # patch it
    patched = client.patch(f"/api/v2/sessions/{made['code']}", {"duration_min": 120},
                           content_type="application/json", **_bearer(write_token)).json()
    assert patched["updated"] == ["duration_min"]
    assert Session.objects.get(code=made["code"]).duration_min == 120
    # invalid patch refused by the frozen rules
    assert client.patch(f"/api/v2/sessions/{made['code']}", {"duration_min": 45},
                        content_type="application/json", **_bearer(write_token)).status_code == 400
    assert client.patch("/api/v2/sessions/NOPE", {"duration_min": 60},
                        content_type="application/json", **_bearer(write_token)).status_code == 404

    # create + patch room
    room = client.post("/api/v2/rooms", {"code": PREFIX + "NEW", "capacity": 55,
                                         "room_type": "lab", "home_dept": DEPT,
                                         "features": ["fume_hood"]},
                       content_type="application/json", **_bearer(write_token)).json()
    assert room["created"] and Room.objects.filter(code=PREFIX + "NEW").exists()
    assert client.patch(f"/api/v2/rooms/{PREFIX + 'NEW'}", {"capacity": 66},
                        content_type="application/json", **_bearer(write_token)).status_code == 200
    assert Room.objects.get(code=PREFIX + "NEW").capacity == 66

    # create request + decide it
    request_made = client.post("/api/v2/requests",
                               {"teacher": "Prof One", "day": 2, "start": "09:00",
                                "duration": 60, "room": PREFIX + "HALL", "reason": "api flag"},
                               content_type="application/json", **_bearer(write_token)).json()
    assert request_made["status"] == "pending"
    decided = client.post(f"/api/v2/requests/{request_made['id']}/decide?action=rejected",
                          **_bearer(write_token)).json()
    assert decided["status"] == "rejected"
    assert ChangeRequest.objects.get(pk=request_made["id"]).decided_at is not None
