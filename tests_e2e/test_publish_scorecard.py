"""Council F5 — the publish-readiness scorecard: one deterministic number plus
the checklist behind it, aggregated read-only from validate_draft, honor_rate
and capacity_waste_report. Golden tests pin the exact score math; the view
mirrors the Validate Draft page's scoping and its one-audit-row precedent.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from scheduler import services
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_power import TeacherAvailability
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "F5-"
DEPT = PREFIX + "DEPT"


def _admin(username="f5-admin"):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    user.is_staff = True
    user.save()
    return user


def _seed_world():
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Room.objects.get_or_create(code=PREFIX + "SNUG", defaults={
        "capacity": 30, "type": "theory", "home_dept": DEPT})
    for code in (PREFIX + "A", PREFIX + "B", PREFIX + "C"):
        Section.objects.get_or_create(code=code, semester=PREFIX + "SEM",
                                      defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": "F5 Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One", "dept": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S2", defaults={
        "course": "F5 Physics", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "B"], "teacher": "Prof Two", "dept": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S3", defaults={
        "course": "F5 Chem", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "C"], "teacher": "Prof Three", "dept": DEPT})
    # Prof One avoids Mon 09:00-10:00; every S1 block hits it.
    TeacherAvailability.objects.get_or_create(
        teacher="Prof One", day=0, start="09:00", end="10:00", kind="avoid")


def _draft(rows) -> TimetableVersion:
    _seed_world()
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT,
                                              state="draft")
    for session_id, teacher, day, start, room in rows:
        Assignment.objects.create(version=version, session_id=session_id, day=day,
                                  start=start, end=f"{int(start[:2]) + 1:02d}{start[2:]}",
                                  room_id=room)
    return version


# --- golden service contracts -------------------------------------------------

def test_golden_blocked_one_hard_two_warnings_scores_zero():
    version = _draft([
        (PREFIX + "S1", "Prof One", 0, "09:00", PREFIX + "HALL"),
        (PREFIX + "S2", "Prof Two", 0, "09:00", PREFIX + "HALL"),  # room double-booked
    ])
    Session.objects.filter(code=PREFIX + "S2").update(combined_strength=200)  # capacity overrun
    card = services.publish_scorecard(version)
    assert card["blocked"] and card["score"] == 0
    assert len(card["hard"]) == 1
    assert "double-booked" in card["hard"][0]
    assert len(card["warnings"]) == 2  # S3 unplaced + S2 strength 200 in a 100-seat room
    assert card["coverage"] == {"placed": 2, "total": 3}
    assert card["honor"]["mean"] == 0  # Prof One's only block sits in the avoid window


def test_golden_clean_draft_scores_exact():
    version = _draft([
        (PREFIX + "S1", "Prof One", 0, "09:00", PREFIX + "HALL"),
        (PREFIX + "S2", "Prof Two", 0, "10:00", PREFIX + "SNUG"),
    ])
    card = services.publish_scorecard(version)
    assert not card["blocked"] and card["hard"] == []
    assert len(card["warnings"]) == 1  # S3 not placed
    # score = 100 * (0.4*2/3 + 0.3*(1-0.2*1) + 0.3*0/100) = round(50.666...) = 51
    assert card["score"] == 51
    assert card["honor"]["mean"] == 0
    assert card["honor"]["rates"] == [{"teacher": "Prof One", "rate": 0},
                                      {"teacher": "Prof Two", "rate": None}]
    assert card["waste_total"] >= 0


def test_scorecard_is_pure_read_and_deterministic():
    version = _draft([
        (PREFIX + "S1", "Prof One", 0, "09:00", PREFIX + "HALL"),
    ])
    audits_before = AuditLog.objects.count()
    with CaptureQueriesContext(connection) as ctx:
        first = services.publish_scorecard(version)
    mutating = [q["sql"] for q in ctx.captured_queries
                if q["sql"].upper().startswith(("INSERT", "UPDATE"))]
    assert mutating == []
    assert AuditLog.objects.count() == audits_before
    assert services.publish_scorecard(version) == first


def test_honor_without_avoid_rows_is_not_scored():
    version = _draft([
        (PREFIX + "S2", "Prof Two", 0, "10:00", PREFIX + "SNUG"),
    ])
    card = services.publish_scorecard(version)
    # Prof Two has no avoid rows: honor component absent, weights renormalized.
    assert card["honor"]["mean"] is None
    assert card["honor"]["rates"] == [{"teacher": "Prof Two", "rate": None}]
    # 100 * (0.4*(1/3) + 0.3*0.8) / 0.7 = round(37.333/0.7) = round(53.33) = 53
    # (missing sessions report as ONE aggregated warning -> warning_free 0.8.)
    assert card["score"] == 53


def test_other_departments_sessions_are_not_counted_missing():
    """A department draft is measured against its own sessions only: another
    department's unplaced session is neither a warning nor a coverage gap."""
    version = _draft([
        (PREFIX + "S1", "Prof One", 1, "09:00", PREFIX + "HALL"),
        (PREFIX + "S2", "Prof Two", 1, "10:00", PREFIX + "SNUG"),
        (PREFIX + "S3", "Prof Three", 1, "11:00", PREFIX + "HALL"),
    ])
    Section.objects.create(code=PREFIX + "OTHER-A", semester=PREFIX + "SEM",
                           department=PREFIX + "OTHER")
    Session.objects.create(code=PREFIX + "OTHER-S1", course="Elsewhere", duration_min=60,
                           combined_strength=20, section_ids=[PREFIX + "OTHER-A"],
                           teacher="Prof Away", dept=PREFIX + "OTHER")
    card = services.publish_scorecard(version)
    assert card["coverage"] == {"placed": 3, "total": 3}
    assert not any("not placed" in warning for warning in card["warnings"])


# --- the HTTP face ------------------------------------------------------------

def test_view_renders_score_and_is_scoped_and_audited_once():
    version = _draft([
        (PREFIX + "S1", "Prof One", 0, "09:00", PREFIX + "HALL"),
        (PREFIX + "S2", "Prof Two", 0, "09:00", PREFIX + "HALL"),
    ])
    _admin()
    client = Client()
    client.force_login(User.objects.get(username="f5-admin"))
    audits_before = AuditLog.objects.count()
    response = client.get(reverse("ui:publish_scorecard", args=[version.pk]))
    assert response.status_code == 200
    body = response.content.decode()
    assert "Score: 0/100" in body and "Blocked" in body
    assert AuditLog.objects.count() == audits_before + 1
    outsider = User.objects.create_user("f5-outsider")
    AppUser.objects.create(name="f5-outsider", role="teacher", user=outsider,
                           department="ELSEWHERE")
    foreign = Client()
    foreign.force_login(outsider)
    assert foreign.get(reverse("ui:publish_scorecard", args=[version.pk])).status_code == 404


def test_publish_table_offers_readiness_for_drafts():
    version = _draft([
        (PREFIX + "S1", "Prof One", 0, "09:00", PREFIX + "HALL"),
    ])
    _admin()
    client = Client()
    client.force_login(User.objects.get(username="f5-admin"))
    response = client.get(reverse("ui:publish_page"))
    body = response.content.decode()
    assert reverse("ui:publish_scorecard", args=[version.pk]) in body
    assert "Readiness" in body


def test_publish_page_states_what_will_change_before_the_buttons():
    """Session 1, chunk 7: a coordinator reads what Publish does before reaching it,
    and merely opening the page never runs the (audited) readiness scorecard."""
    version = _draft([
        (PREFIX + "S1", "Prof One", 0, "09:00", PREFIX + "HALL"),
    ])
    _admin()
    client = Client()
    client.force_login(User.objects.get(username="f5-admin"))
    before = AuditLog.objects.filter(action="publish_scorecard").count()
    body = client.get(reverse("ui:publish_page")).content.decode()

    assert 'id="publish-check"' in body
    assert body.index('id="publish-check"') < body.index('id="drafts-grid"')
    card = body[body.index('id="publish-check"'):body.index('id="drafts-grid"')]
    for sentence in (
        "Publishing replaces the week teachers and students see.",
        "ERP reads the published snapshot only. Drafts are not visible to them.",
        "Nothing is published until you press Publish on a specific draft.",
        "Press Readiness on that draft first.",
        "fix the hard violations before publishing",
        "Archive hides a published week from ERP. It does not delete history.",
    ):
        assert sentence in card, sentence
    # The per-draft controls are still there and still explicit, not fired on load.
    assert "Readiness" in body and reverse("ui:publish_scorecard", args=[version.pk]) in body
    url_at = body.index(reverse("ui:publish_scorecard", args=[version.pk]))
    scorecard_tag = body[body.rindex("<a ", 0, url_at):body.index(">", url_at)]
    assert "hx-trigger" not in scorecard_tag
    assert AuditLog.objects.filter(action="publish_scorecard").count() == before
    for label in ("Validate", "Lint", "Publish dept only", "Edit grid"):
        assert label in body, label
