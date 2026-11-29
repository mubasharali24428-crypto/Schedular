"""Phase 5 — hardening: publish lock (5.1), token rate limits (5.2), error
capture (5.3), analytics (5.4/5.5), per-version engine + shadow (5.6),
TimeSlot canon (5.7), explicit identity links (5.8).
"""
from __future__ import annotations

import logging

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client, override_settings
from django.urls import reverse

from scheduler import analytics, services
from scheduler.dblocks import semester_lock, supports_publish_locks, term_lock
from scheduler.error_report import ErrorReportHandler
from scheduler.models import ChangeRequest, Room, Session, Student
from scheduler.models_assignments import Assignment
from scheduler.models_errors import ErrorEvent
from scheduler.models_identity import StudentIdentityLink
from scheduler.models_publish import SolveRun
from scheduler.models_token import ApiToken
from scheduler.models_version import TimetableVersion
from scheduler.timeslots import TermLabel, TimeSlot, format_hhmm, parse_day, parse_hhmm

pytestmark = pytest.mark.django_db

PREFIX = "P5-"
DEPT = PREFIX + "DEPT"


def _admin(username="p5-admin"):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    user.is_staff = True
    user.save()
    return user


def _published_world():
    """Draft-first: S1 Mon 09:00-10:00 @ HALL (Prof One), S2 Tue 10:00-11:00 @ SNUG."""
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Room.objects.get_or_create(code=PREFIX + "SNUG", defaults={
        "capacity": 30, "type": "theory", "home_dept": DEPT})
    from scheduler.models_section import Section
    for code in (PREFIX + "A", PREFIX + "B"):
        Section.objects.get_or_create(code=code, semester=PREFIX + "SEM",
                                      defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": "P5 Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One"})
    Session.objects.get_or_create(code=PREFIX + "S2", defaults={
        "course": "P5 Physics", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "B"], "teacher": "Prof Two"})
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT,
                                              state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    Assignment.objects.create(version=version, session_id=PREFIX + "S2", day=1,
                              start="10:00", end="11:00", room_id=PREFIX + "SNUG")
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    return version


# --- 5.1 -------------------------------------------------------------------------

def test_term_lock_vendor_matrix():
    """The lock capability follows the vendor (dblocks.py matrix): Postgres
    locks for real, anything else is a documented no-op that never raises."""
    from django.db import connections

    is_pg = connections["default"].vendor == "postgresql"
    assert supports_publish_locks() is is_pg
    if is_pg:
        import django.db.transaction as _tx

        with _tx.atomic():
            assert term_lock("s", "d") is True
            assert semester_lock("s") is True
    else:
        assert term_lock("s", "d") is False
        assert semester_lock("s") is False


def test_semester_lock_is_a_different_key_than_term_lock():
    """The semester lock must not collide with any (semester, department) key,
    or a same-department publish would silently serialize nothing extra while
    pretending to guard every department."""
    from scheduler.dblocks import _key_int

    assert _key_int("publish:S:*") != _key_int("publish:S:CSE")
    assert _key_int("publish:S:*") != _key_int("publish:S:MECH")


def test_publish_still_works_with_lock_helper(tmp_path):
    """The lock helper in the publish transaction changes nothing on SQLite."""
    _published_world()
    draft = TimetableVersion.objects.create(semester=PREFIX + "SEM2", department=DEPT)
    version, placed, _conflicts, how = services.publish_version(draft.pk)
    assert version.state == "published" and how


# --- 5.2 -------------------------------------------------------------------------

def _auth(token):
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def test_token_rate_limit_and_counter():
    from django.core.cache import cache

    cache.clear()  # the file cache outlives test DBs; token pks repeat
    _published_world()
    _row, plaintext = ApiToken.generate(label="limited", scopes=("read",))
    client = Client()
    with override_settings(SCHED_API_RATE_LIMIT=3):
        statuses = [client.get("/api/v2/versions", **_auth(plaintext)).status_code
                    for _ in range(5)]
    assert statuses[:3] == [200, 200, 200]
    assert statuses[3] == 429 and statuses[4] == 429
    _row.refresh_from_db()
    assert _row.request_count == 5  # rejected authenticated calls count too


def test_rate_limit_fails_open_on_cache_error():
    from scheduler.api import _rate_limit_key

    class BoomPrincipal:
        token_pk = 1

    class BoomCache:
        def get(self, *a, **k):
            raise RuntimeError("cache down")

        def set(self, *a, **k):
            raise RuntimeError("cache down")

    import django.core.cache
    original = django.core.cache.cache
    django.core.cache.cache = BoomCache()
    try:
        from django.core.cache import cache  # noqa: F401 — prove import path unaffected
        from django.test.client import RequestFactory
        request = RequestFactory().get("/")
        assert _rate_limit_key(request, BoomPrincipal())[1] is True
    finally:
        django.core.cache.cache = original


# --- 5.3 -------------------------------------------------------------------------

def test_error_handler_captures_with_request_id():
    record = logging.LogRecord("scheduler.test", logging.ERROR, __file__, 1,
                               "boom happened", None, None)
    record.request_id = "rid-123"
    record.status_code = 500
    ErrorReportHandler().emit(record)
    row = ErrorEvent.objects.get(request_id="rid-123")
    assert row.level == "ERROR" and row.status == 500
    assert "boom happened" in row.message


def test_error_handler_never_raises():
    class BadRecord:
        name = "x"
        level = logging.ERROR
        levelname = "ERROR"
        message = "y"

        def getMessage(self):
            raise RuntimeError("no")

    ErrorReportHandler().emit(BadRecord())  # must not raise
    assert ErrorEvent.objects.count() == 0


def test_errors_page_renders_for_admin():
    _admin()
    ErrorEvent.objects.create(logger_name="scheduler", level="ERROR",
                              message="captured", request_id="r1")
    client = Client()
    client.force_login(User.objects.get(username="p5-admin"))
    body = client.get(reverse("ui:errors_page")).content.decode()
    assert "captured" in body and "r1" in body


# --- 5.4/5.5 ----------------------------------------------------------------------

def test_utilization_report_and_csv():
    _published_world()
    Session.objects.create(code=PREFIX + "GHOST", course="Never placed",
                           duration_min=60, combined_strength=5,
                           section_ids=[PREFIX + "A"], teacher="Prof One")
    report = analytics.utilization_report()
    assert report["label"] == f"{PREFIX}SEM/{DEPT}"
    by_room = {row["room"]: row for row in report["rooms"]}
    assert by_room[PREFIX + "HALL"]["minutes"] == 60
    assert report["unassigned"] == {"count": 1, "total": 3, "pct": 33}
    assert any(row["label"] == report["label"] for row in report["trend"])
    csv_text = analytics.utilization_csv(report)
    assert f"room,{PREFIX}HALL,theory,60" in csv_text
    assert "summary,unassigned_sessions,,1," in csv_text


def test_analytics_page_and_csv_download():
    _admin()
    _published_world()
    client = Client()
    client.force_login(User.objects.get(username="p5-admin"))
    page = client.get(reverse("ui:analytics_page"))
    assert page.status_code == 200 and "room utilization" in page.content.decode()
    download = client.get(reverse("ui:analytics_page"), {"format": "csv"})
    assert download["Content-Type"].startswith("text/csv")


def test_request_analytics_decision_times():
    from django.utils import timezone as tz

    base = tz.now()
    for i, (status, age_hours) in enumerate(
            [("pending", None), ("approved", 2), ("rejected", 10), ("approved", 4)]):
        change = ChangeRequest.objects.create(
            teacher=f"T{i}", proposed_day=0, proposed_start="09:00",
            proposed_room=PREFIX + "HALL", status=status,
            created_at=base - __import__("datetime").timedelta(hours=48))
        if status != "pending":
            change.decided_at = base - __import__("datetime").timedelta(hours=48 - age_hours)
            change.save()
    stats = analytics.request_analytics()
    assert stats["total"] == 4 and stats["approval_rate"] == 67
    assert stats["decided_with_age"] == 3
    assert stats["hotspots"][0]["room"] == PREFIX + "HALL"
    assert stats["median_decision"] is not None


def test_decide_change_request_stamps_decided_at():
    _admin()
    change = ChangeRequest.objects.create(teacher="Prof One", proposed_day=0,
                                          proposed_start="09:00", created_at=__import__("django.utils.timezone", fromlist=["now"]).now())
    services.decide_change_request(User.objects.get(username="p5-admin"), change.pk, "approved")
    change.refresh_from_db()
    assert change.status == "approved" and change.decided_at is not None


# --- 5.6 -------------------------------------------------------------------------

def test_per_version_engine_choice_recorded():
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    from scheduler.models_section import Section
    Section.objects.get_or_create(code=PREFIX + "A", semester=PREFIX + "SEM",
                                  defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": "P5 Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One"})
    draft = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT,
                                            engine="cpsat")
    from scheduler.assignments_api import solve_and_store
    solve_and_store(draft)
    assert SolveRun.objects.filter(version=draft, engine="cpsat").exists()


def test_new_version_without_engine_follows_the_env_default(monkeypatch):
    """A version created without an engine must not shadow SCHED_SOLVER_ENGINE."""
    monkeypatch.setenv("SCHED_SOLVER_ENGINE", "cpsat")
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    from scheduler.models_section import Section
    Section.objects.get_or_create(code=PREFIX + "A", semester=PREFIX + "SEM",
                                  defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": "P5 Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One"})
    draft = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT)
    from scheduler.assignments_api import solve_and_store
    solve_and_store(draft)
    assert SolveRun.objects.filter(version=draft, engine="cpsat").exists()


def test_shadow_page_runs_comparison():
    _admin()
    _published_world()
    client = Client()
    client.force_login(User.objects.get(username="p5-admin"))
    response = client.post(reverse("ui:shadow_page"))
    body = response.content.decode()
    assert "bench deltas" in body and "Heuristic" in body


# --- 5.7 -------------------------------------------------------------------------

def test_timeslot_canon():
    assert parse_hhmm("09:30") == 570 and parse_hhmm("9:30") == 570
    assert parse_hhmm(570) == 570  # idempotent on minutes
    assert parse_hhmm("9:99") is None and parse_hhmm("") is None
    assert format_hhmm(570) == "09:30"
    assert parse_day("monday") == 0 and parse_day(3) == 3 and parse_day("nope") is None
    a = TimeSlot.parse(0, "09:00", "10:00")
    b = TimeSlot.parse(0, "09:30", "10:30")
    c = TimeSlot.parse(1, "09:00", "10:00")
    assert a.overlaps(b) and not a.overlaps(c)
    assert TimeSlot.parse(0, "10:00", "09:00") is None


def test_term_label_canon():
    assert TermLabel.parse("Fall 2026") == TermLabel.parse("fall-2026") == ("fall", 2026)
    assert TermLabel.parse("Autumn 2026").display() == "Fall 2026"
    assert TermLabel.parse("Spring 2027").next_term() == ("summer", 2027)
    assert TermLabel.parse("Fall 2026") < TermLabel.parse("Spring 2027")
    assert TermLabel.parse("Bogus 20X6") is None


# --- 5.8 -------------------------------------------------------------------------

def _student(name="Stu Dent", roll="R1"):
    return Student.objects.create(erp_id=f"ERP-{roll}", roll_number=roll, name=name,
                                  department=DEPT, semester=PREFIX + "SEM", year=1)


def test_name_match_no_longer_links():
    _student(name="same name")  # the row a name-guess used to reach
    user = User.objects.create_user("same name", password="x")
    from scheduler.student_identity import linked_student
    assert linked_student(user) is None  # the removed fallback, pinned dead


def test_identity_link_flow_over_http():
    admin = _admin()
    student = _student(roll="R2")
    user = User.objects.create_user("stud2", password="x")
    client = Client()
    client.force_login(user)
    # Unlinked: the timetable view says request a link.
    body = client.get(reverse("ui:student_own")).content.decode()
    assert "linked to your account" in body
    # Request + admin approve.
    client.post(reverse("ui:student_link_request"), {"student": student.pk, "note": "roll R2"})
    assert StudentIdentityLink.objects.filter(user=user, status="pending").exists()
    client.force_login(admin)
    link = StudentIdentityLink.objects.get(user=user)
    client.post(reverse("ui:student_link_decide", args=[link.pk]), {"action": "approve"})
    client.force_login(user)
    body = client.get(reverse("ui:student_own")).content.decode()
    assert "linked to your account" not in body
    assert student.roll_number in body


def test_profile_erp_id_still_links():
    student = _student(roll="R3")
    user = User.objects.create_user("stud3", password="x")
    from scheduler.models_version import AppUser
    profile = AppUser.for_user(user)
    profile.erp_id, profile.role = student.erp_id, "student"
    profile.save()
    from scheduler.student_identity import linked_student
    assert linked_student(user) == student
