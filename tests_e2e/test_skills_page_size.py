"""The /skills/ page used to render one <form> + CSRF token per course x teacher
cell — 6.5 MB of HTML on a realistic dataset. It is now a summary grid with an
HTMX per-teacher editor, and the POST accepts both shapes.

These tests pin the size that made it unusable, the save semantics of the row
editor (an unticked box REVOKES, which only works because every rendered course
is also sent as `seen_course`), and the legacy single-grant form.
"""
from __future__ import annotations

import pytest
from django.urls import reverse

from scheduler.models import Session
from scheduler.models_power import TeacherSkill

COURSE_A = "CS-110 Fundamentals of Computer Programming"
COURSE_B = "MATH-101 Calculus & Analytical Geometry"


@pytest.fixture
def writer(client, django_user_model):
    user = django_user_model.objects.create_superuser("zz-skill-writer", "s@x.invalid", "pw-1")
    client.force_login(user)
    yield client
    user.delete()


@pytest.fixture
def sessions(db):
    Session.objects.filter(code__in=["ZZ-SK-1", "ZZ-SK-2"]).delete()
    rows = [Session(code="ZZ-SK-1", course=COURSE_A, duration_min=90, section_ids=["ZZS1"],
                    combined_strength=45, teacher="t-zz-skill", dept="CSE"),
            Session(code="ZZ-SK-2", course=COURSE_B, duration_min=90, section_ids=["ZZS1"],
                    combined_strength=45, teacher="t-zz-skill", dept="CSE")]
    Session.objects.bulk_create(rows)
    yield rows
    Session.objects.filter(code__in=["ZZ-SK-1", "ZZ-SK-2"]).delete()
    TeacherSkill.objects.filter(teacher="t-zz-skill").delete()


def test_skills_page_stays_small(writer, sessions):
    body = writer.get(reverse("ui:skills_page")).content.decode()
    assert body.count("<form") <= 10, "a form per cell is what made the page megabytes"
    assert len(body) < 500_000, f"{len(body)} bytes of HTML for one page"
    assert "Edit" in body and "skill-editor-1" in body


def test_row_editor_grants_and_revokes(writer, sessions):
    TeacherSkill.objects.create(teacher="t-zz-skill", course=COURSE_B)
    writer.post(reverse("ui:skills_page"), {
        "teacher": "t-zz-skill",
        "seen_course": [COURSE_A, COURSE_B],
        "course": [COURSE_A],           # B rendered but left unticked
    })
    held = set(TeacherSkill.objects.filter(teacher="t-zz-skill").values_list("course", flat=True))
    assert held == {COURSE_A}, held


def test_single_grant_form_still_works(writer, sessions):
    writer.post(reverse("ui:skills_page"),
                {"teacher": "t-zz-skill", "course": COURSE_A, "action": "on"})
    assert TeacherSkill.objects.filter(teacher="t-zz-skill", course=COURSE_A).exists()
    writer.post(reverse("ui:skills_page"),
                {"teacher": "t-zz-skill", "course": COURSE_A, "action": "off"})
    assert not TeacherSkill.objects.filter(teacher="t-zz-skill", course=COURSE_A).exists()


def test_teacher_editor_fragment_lists_scope_courses(writer, sessions):
    response = writer.get(reverse("ui:teacher_skills", args=["t-zz-skill"]))
    assert response.status_code == 200
    body = response.content.decode()
    assert COURSE_A in body
    assert COURSE_B.replace("&", "&amp;") in body  # the template auto-escapes "&"
    assert 'name="seen_course"' in body
