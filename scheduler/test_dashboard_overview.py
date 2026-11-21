"""Dashboard overview: today's placements, publication status, needs-attention."""
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from scheduler.models import ChangeRequest, Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db


def week(department, *, code, course, day, room="D-1", state="published"):
    Room.objects.get_or_create(code=room, defaults={"capacity": 40, "type": "theory"})
    Session.objects.get_or_create(code=code, defaults={
        "course": course, "duration_min": 60, "combined_strength": 20,
        "section_ids": ["S-1"], "dept": department,
    })
    version = TimetableVersion.objects.create(semester="F24", department=department)
    Assignment.objects.create(version=version, session_id=code, room_id=room,
                              day=day, start="09:00", end="10:00")
    if state != "draft":
        version.state = state
        version.save(update_fields=["state"])
    return version


@pytest.fixture
def admin_client():
    admin = User.objects.create_superuser("dash-admin", password="test")
    client = Client()
    client.force_login(admin)
    return client, admin


def test_today_panel_lists_todays_published_blocks(admin_client):
    client, _ = admin_client
    today = timezone.localdate().weekday()
    week("CSE", code="CS-201", course="Algorithms", day=today)
    response = client.get("/")
    assert response.status_code == 200
    assert [row["session_id"] for row in response.context["today_rows"]] == ["CS-201"]
    assert response.context["today_rows"][0]["course"] == "Algorithms"
    body = response.content.decode()
    assert "Today ·" in body
    assert "Algorithms" in body and "D-1" in body
    assert response.context["publication"]["label"] == "F24/CSE"


def test_empty_workspace_explains_the_next_step(admin_client):
    client, _ = admin_client
    response = client.get("/")
    titles = [item["title"] for item in response.context["attention"]]
    assert "Nothing published yet" in titles
    assert "AI assistant not connected" in titles
    assert response.context["today_rows"] == []
    assert "Nothing is published yet" in response.content.decode()


def test_pending_requests_appear_as_attention(admin_client):
    client, _ = admin_client
    ChangeRequest.objects.create(teacher="t-rao", reason="Clash", status="pending")
    response = client.get("/")
    assert "1 request waiting" in [item["title"] for item in response.context["attention"]]
    assert response.context["kpi"]["requests"] == 1


def test_newer_draft_is_flagged(admin_client):
    client, _ = admin_client
    published = week("CSE", code="CS-201", course="Algorithms", day=0)
    draft = week("CSE", code="CS-202", course="Draft course", day=0, state="draft")
    # auto_now timestamps can land in the same microsecond under a test clock.
    TimetableVersion.objects.filter(pk=draft.pk).update(
        updated_at=published.updated_at + timedelta(minutes=1))
    response = client.get("/")
    assert "A draft is newer than the published week" in [
        item["title"] for item in response.context["attention"]]


def test_room_use_panel_caps_a_long_list(admin_client):
    """The heatmap lists every room; a big faculty must not dump 90 rows of
    0.0% onto the first screen. Cap the list to the top rooms by utilisation
    and surface the full count so the truncation is honest."""
    client, _ = admin_client
    Room.objects.bulk_create([Room(code=f"R{i:02d}", capacity=40, type="theory")
                              for i in range(20)])
    version = TimetableVersion.objects.create(semester="F24", department="CSE")
    for i in range(20):
        Session.objects.create(code=f"CS-{i:03d}", course=f"Course {i}",
                               duration_min=60, combined_strength=20,
                               section_ids=["S-1"], dept="CSE")
        Assignment.objects.create(version=version, session_id=f"CS-{i:03d}",
                                  room_id=f"R{i:02d}", day=i % 5,
                                  start="09:00", end="10:00")
    version.state = "published"          # publish only after the rows exist (D2)
    version.save(update_fields=["state"])
    response = client.get("/")
    assert response.context["heatmap_total"] == 20
    assert len(response.context["heatmap"]) == 15
    assert "showing top 15 of 20" in response.content.decode()


def test_room_use_panel_notes_nothing_when_under_the_cap(admin_client):
    client, _ = admin_client
    week("CSE", code="CS-201", course="Algorithms", day=0)
    response = client.get("/")
    assert response.context["heatmap_total"] == len(response.context["heatmap"])
    assert "showing top" not in response.content.decode()


def test_today_panel_stays_department_scoped():
    today = timezone.localdate().weekday()
    week("OWN", code="OWN-1", course="Own course", day=today)
    week("OTHER", code="OTHER-1", course="Other course", day=today)
    teacher = User.objects.create_user("dash-teacher")
    AppUser.objects.create(user=teacher, name="dash-teacher", department="OWN")
    client = Client()
    client.force_login(teacher)
    response = client.get("/")
    assert response.status_code == 200
    assert [row["session_id"] for row in response.context["today_rows"]] == ["OWN-1"]
    body = response.content.decode()
    assert "Own course" in body
    assert "Other course" not in body and "OTHER-1" not in body
