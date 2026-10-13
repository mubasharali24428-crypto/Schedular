"""R3.1 / F-22 -- a student whose term has a published version gets their enrolled courses
from both the API and the UI. Before this the two views raised FieldError (`select_related`
on string-code columns, filtered with Session primary keys), so the feature never worked."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from scheduler.models import Room, Session, Student, StudentEnrollment
from scheduler.models_assignments import Assignment
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db


@pytest.fixture
def term():
    student = Student.objects.create(
        erp_id="E1", roll_number="R1", name="Stu", department="CSE", semester="Fall 2026", year=2)
    section = Section.objects.create(code="S1", semester="Fall 2026", department="CSE")
    theory = Session.objects.create(
        code="CS101-th", course="Algorithms", duration_min=60, combined_strength=30,
        section_ids=["S1"], teacher="Dr A")
    lab = Session.objects.create(
        code="CS101-lab", course="Algorithms Lab", duration_min=120, combined_strength=30,
        section_ids=["S1"], teacher="Dr B")
    other = Session.objects.create(  # not enrolled: must not appear
        code="CS999", course="Other", duration_min=60, combined_strength=30, teacher="Dr Z")
    for s in (theory, lab):
        StudentEnrollment.objects.create(student=student, section=section, session=s)
    Room.objects.create(code="R101", type="theory", capacity=60)
    Room.objects.create(code="L201", type="lab", capacity=30)
    version = TimetableVersion.objects.create(semester="Fall 2026", department="CSE", state="published")
    Assignment.objects.bulk_create([
        Assignment(version=version, session_id="CS101-lab", day=2, start="14:30", end="16:30", room_id="L201"),
        Assignment(version=version, session_id="CS101-th", day=0, start="09:00", end="10:00", room_id="R101"),
        Assignment(version=version, session_id=other.code, day=1, start="09:00", end="10:00", room_id="R101"),
    ])
    return student


@pytest.fixture
def admin():
    client = Client()
    client.force_login(get_user_model().objects.create_superuser("r31-admin"))
    return client


def test_api_returns_the_enrolled_published_timetable_sorted(term, admin):
    data = admin.get(f"/api/v1/students/{term.id}/").json()
    assert data["success"] and data["version"]["state"] == "published"
    assert [(c["session_code"], c["day"], c["room"], c["room_type"]) for c in data["courses"]] == [
        ("CS101-th", 0, "R101", "theory"), ("CS101-lab", 2, "L201", "lab")]
    assert [t["day_name"] for t in data["timetable"]] == ["Monday", "Wednesday"]


def test_ui_renders_the_same_timetable(term, admin):
    from django.urls import reverse
    response = admin.get(reverse("ui:student_timetable", args=[term.id]))
    assert response.status_code == 200
    assert [c["session_code"] for c in response.context["courses"]] == ["CS101-th", "CS101-lab"]
    assert "Algorithms" in response.content.decode() and "Other" not in response.content.decode()


def test_no_published_version_gives_an_empty_timetable_not_an_error(term, admin):
    TimetableVersion.objects.filter(state="published").update(state="draft")
    data = admin.get(f"/api/v1/students/{term.id}/").json()
    assert data["success"] and data["version"] is None and data["courses"] == []


def test_drafts_never_reach_a_student(term, admin):
    draft = TimetableVersion.objects.create(semester="Fall 2026", department="CSE", state="draft")
    Assignment.objects.create(version=draft, session_id="CS101-th", day=4, start="16:00", end="17:00", room_id="R101")
    days = [c["day"] for c in admin.get(f"/api/v1/students/{term.id}/").json()["courses"]]
    assert 4 not in days
