"""1.7 — the pre-publish lint: recurrence.build_report + rules validation per version.

Golden service tests pin the exact counts for a crafted week (one room overlap,
one instructor overlap, one student overlap, one capacity warning, two rule
issues), determinism and read-onlyness. The HTTP face pins the page contract:
same scoping and audit precedent as Validate/Readiness, wired from the publish
table and the draft grid.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from scheduler import services
from scheduler.models import Room, Session, Student, StudentEnrollment
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "LINT-"
DEPT = PREFIX + "DEPT"


def _seed_sessions():
    Section.objects.get_or_create(code=PREFIX + "SEC", semester=PREFIX + "SEM",
                                  defaults={"department": DEPT})
    student = Student.objects.get_or_create(
        roll_number=PREFIX + "STU", defaults={
            "erp_id": PREFIX + "ERP", "name": "Lint Student",
            "department": DEPT, "semester": PREFIX + "SEM", "year": 2})[0]
    a = Session.objects.get_or_create(code=PREFIX + "A", defaults={
        "course": "Lint Course A", "duration_min": 60, "combined_strength": 30,
        "section_ids": [PREFIX + "SEC"], "teacher": "Dr Over"})[0]
    # B: same teacher and overlapping time as A (instructor + room conflict),
    # strength 200 in a 60-seat room (capacity warning), duration 200 (rule issue).
    b = Session.objects.get_or_create(code=PREFIX + "B", defaults={
        "course": "Lint Course B", "duration_min": 200, "combined_strength": 200,
        "section_ids": [PREFIX + "SEC"], "teacher": "Dr Over"})[0]
    # C: empty section_ids (rule issue), placed cleanly.
    c = Session.objects.get_or_create(code=PREFIX + "C", defaults={
        "course": "Lint Course C", "duration_min": 60, "combined_strength": 10,
        "section_ids": [], "teacher": "Dr Solo"})[0]
    for session in (a, b):
        StudentEnrollment.objects.get_or_create(
            student=student, section=Section.objects.get(code=PREFIX + "SEC"),
            session=session, defaults={"is_active": True})
    return a, b, c


def _seed_world():
    _seed_sessions()
    Room.objects.get_or_create(code=PREFIX + "R1", defaults={
        "capacity": 60, "type": "theory", "home_dept": DEPT})
    version = TimetableVersion.objects.create(
        semester=PREFIX + "SEM", department=DEPT, state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "A",
                              day=0, start="09:00", end="10:00", room_id=PREFIX + "R1")
    Assignment.objects.create(version=version, session_id=PREFIX + "B",
                              day=0, start="09:30", end="10:30", room_id=PREFIX + "R1")
    Assignment.objects.create(version=version, session_id=PREFIX + "C",
                              day=1, start="09:00", end="10:00", room_id=PREFIX + "R1")
    return version


# --- golden service tests -----------------------------------------------------

def test_lint_draft_counts_a_crafted_week():
    version = _seed_world()
    report = services.lint_draft(version)
    counts = report["counts"]
    assert counts["meetings"] == 3 and counts["occurrences"] == 3
    assert counts["room_conflicts"] == 1
    assert counts["instructor_conflicts"] == 1
    assert counts["student_conflicts"] == 1
    assert counts["warnings"] == 1
    assert report["conflicts"]["room"][0]["detail"] == f"room {PREFIX}R1"
    assert report["conflicts"]["instructor"][0]["detail"] == "instructor Dr Over"
    assert report["conflicts"]["student"][0]["detail"] == f"student {PREFIX}ERP"
    assert report["warnings"][0]["kind"] == "capacity"
    assert [issue["session_id"] for issue in report["rule_issues"]] == [
        PREFIX + "B", PREFIX + "C"]
    assert "duration_min must be 60-180" in report["rule_issues"][0]["errors"]
    assert "section_ids must be non-empty" in report["rule_issues"][1]["errors"]


def test_lint_draft_is_deterministic_and_read_only():
    version = _seed_world()
    first = services.lint_draft(version)
    with CaptureQueriesContext(connection) as ctx:
        second = services.lint_draft(version)
    writes = [q["sql"] for q in ctx.captured_queries
              if q["sql"].lstrip().upper().startswith(("INSERT", "UPDATE"))]
    assert writes == [], "the lint is a read: no rows written while measuring"
    assert first == second, "same draft, same week -> byte-identical report"


def test_lint_draft_empty_is_clean():
    version = TimetableVersion.objects.create(
        semester=PREFIX + "SEM", department=DEPT, state="draft")
    report = services.lint_draft(version)
    assert report["counts"]["occurrences"] == 0
    assert report["counts"]["warnings"] == 0
    assert report["rule_issues"] == []
    assert report["meeting_count"] == 0


# --- the HTTP face -------------------------------------------------------------

def _client_for(username="lint-admin", department=None):
    user = User.objects.create_user(username, password="x")
    if department is None:
        user.is_staff = True
        user.save()
    else:
        # a scoped viewer: teacher role + an AppUser department pins the scope
        AppUser.objects.create(user=user, name=username, role="teacher",
                               department=department)
    client = Client()
    client.force_login(user)
    return client


def test_lint_page_renders_the_report_and_audits_the_run():
    version = _seed_world()
    client = _client_for()
    before = AuditLog.objects.filter(action="lint_draft").count()
    response = client.get(reverse("ui:lint_draft", args=[version.pk]))
    assert response.status_code == 200
    body = response.content.decode()
    assert "Pre-publish lint" in body
    assert "Lint Course A" in body and "Lint Course B" in body
    assert f">{PREFIX}R1</td>" in body or f"{PREFIX}R1" in body, "room conflict lead present"
    assert "duration_min must be 60-180" in body
    assert AuditLog.objects.filter(action="lint_draft").count() == before + 1


def test_lint_page_hides_a_foreign_department_version():
    version = _seed_world()
    client = _client_for(username="lint-other", department="OTHER-DEPT")
    assert client.get(reverse("ui:lint_draft", args=[version.pk])).status_code == 404


def test_lint_page_is_reachable_from_the_publish_table_and_draft_grid():
    version = _seed_world()
    client = _client_for()
    lint_url = reverse("ui:lint_draft", args=[version.pk])
    publish_body = client.get(reverse("ui:publish_page")).content.decode()
    assert lint_url in publish_body, "the publish table must link the lint page"
    grid_body = client.get(reverse("ui:draft_grid", args=[version.pk])).content.decode()
    assert lint_url in grid_body, "the draft editor must link the lint page"
