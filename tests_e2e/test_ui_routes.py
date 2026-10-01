"""A0-unblock smoke test — prove the delivered templates are actually reachable.

Written because "templates exist" was true while nothing rendered: `config/urls.py`
was empty and no view called render(). Every page, form, action and fragment below
is exercised through Django's test client, so a regression in the wiring fails here
rather than silently shipping another ten unreachable files.

Needs Django installed (`pip install -r requirements.txt`); the other tests_e2e
files stay Django-free.
"""
from __future__ import annotations

import os

import django
import pytest
from django.core.management import call_command

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.test import Client  # noqa: E402  (after django.setup())
from django.urls import reverse  # noqa: E402

from scheduler.models import ChangeRequest, Room, Session  # noqa: E402
from scheduler.models_assignments import Assignment  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402
from scheduler.models_windows import RoomWindow  # noqa: E402


@pytest.fixture(scope="module")
def client():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    return Client()


@pytest.fixture
def clean_ui_test_rows():
    """Own teardown: a leftover UITEST row made the second run fail on the unique
    (semester, department, state) constraint — the test has to clean up after itself."""
    TimetableVersion.objects.filter(semester__startswith="UITEST").delete()
    Assignment.objects.filter(version__semester__startswith="UITEST").delete()
    yield
    TimetableVersion.objects.filter(semester__startswith="UITEST").delete()
    Assignment.objects.filter(version__semester__startswith="UITEST").delete()
    ChangeRequest.objects.filter(teacher__startswith="UITEST-T").delete()


PAGES = {
    "ui:dashboard": ["Dashboard", "kpi-sessions"],
    "ui:sections": ["Sections", "Department"],
    "ui:rooms": ["Rooms", "R101"],
    "ui:sessions": ["Sessions", "CS101"],
    "ui:teachers": ["Teachers", "t-rao"],
    "ui:windows": ["Room Windows", "MOCK:freshers"],
    "ui:requests": ["Request Queue", "pending"],
    "ui:publish_page": ["Published", "draft"],
    "ui:export": ["Export", "Export CSV"],
}


@pytest.mark.parametrize("name,markers", sorted(PAGES.items()))
def test_every_page_renders_with_real_data(client, name, markers):
    response = client.get(reverse(name))
    assert response.status_code == 200, name
    body = response.content.decode()
    for marker in markers:
        assert marker in body, f"{name} missing {marker!r}"


def test_partial_endpoints_feed_the_htmx_grids(client):
    for name, marker in (("ui:sessions_partial", "Duration"), ("ui:rooms_partial", "Capacity"), ("ui:teachers_partial", "Requests")):
        response = client.get(reverse(name))
        assert response.status_code == 200 and marker in response.content.decode(), name


def test_admin_is_mounted_and_asks_for_a_login(client):
    response = client.get("/admin/")
    assert response.status_code in (200, 302), response.status_code
    assert response.status_code == 302 and "/admin/login/" in response["Location"]


def test_room_form_creates_then_deletes(client):
    response = client.post(reverse("ui:rooms"), {"name": "UITEST-ROOM", "capacity": 55, "type": "lab", "home_dept": "TEST"})
    assert response.status_code == 200 and "UITEST-ROOM" in response.content.decode()
    room = Room.objects.get(code="UITEST-ROOM")
    assert (room.capacity, room.type) == (55, "lab")
    response = client.post(reverse("ui:room_delete", args=[room.pk]))
    assert response.status_code == 200
    assert not Room.objects.filter(code="UITEST-ROOM").exists()


def test_session_form_validates_then_creates(client):
    bad = client.post(reverse("ui:sessions"), {"course": "UITEST-BAD", "duration_min": 15, "section_ids": "A"})
    assert "Session not created" in bad.content.decode()
    assert not Session.objects.filter(course="UITEST-BAD").exists()

    good = client.post(reverse("ui:sessions"), {"course": "UITEST-GOOD", "duration_min": 90, "section_ids": "A, B", "is_merged": "true"})
    assert "UITEST-GOOD" in good.content.decode()
    session = Session.objects.get(course="UITEST-GOOD")
    assert session.section_ids == ["A", "B"] and session.is_merged is True
    client.post(reverse("ui:session_delete", args=[session.pk]))
    assert not Session.objects.filter(course="UITEST-GOOD").exists()


def test_window_form_forces_a_mock_or_official_label(client):
    response = client.post(reverse("ui:windows"), {"room_id": "R101", "days": "MWF", "start": "09:00", "end": "11:00", "applies_to": "freshers"})
    assert "MOCK:freshers" in response.content.decode(), "an unlabelled timing must never be stored"
    window = RoomWindow.objects.filter(days=[0, 2, 4], start="09:00").first()
    assert window is not None and window.applies_to == "MOCK:freshers"
    client.post(reverse("ui:window_delete", args=[window.pk]))
    assert not RoomWindow.objects.filter(pk=window.pk).exists()


def test_window_form_rejects_an_impossible_range(client):
    response = client.post(reverse("ui:windows"), {"room_id": "R101", "days": "MWF", "start": "12:00", "end": "09:00"})
    assert "Window not added" in response.content.decode()


def make_request(teacher: str) -> ChangeRequest:
    """Own rows, not seeded ones: the queue test must not depend on run order."""
    return ChangeRequest.objects.create(
        teacher=teacher, proposed_day=1, proposed_start="09:30", proposed_duration=90,
        proposed_room="R101", reason="UITEST", status="pending",
    )


def test_request_queue_approves_and_rejects(client):
    pending = make_request("UITEST-T1")
    assert client.post(reverse("ui:request_approve", args=[pending.pk])).status_code == 200
    pending.refresh_from_db()
    assert pending.status == "approved"

    other = make_request("UITEST-T2")
    client.post(reverse("ui:request_reject", args=[other.pk]))
    other.refresh_from_db()
    assert other.status == "rejected"


def test_publish_and_archive_redirect_back_to_the_page(client, clean_ui_test_rows):
    draft = TimetableVersion.objects.create(semester="UITEST", department="UITEST", state="draft")
    response = client.post(reverse("ui:publish", args=[draft.pk]))
    assert response.status_code == 204 and response["HX-Redirect"].endswith(reverse("ui:publish_page"))
    draft.refresh_from_db()
    assert draft.state == "published"

    response = client.post(reverse("ui:archive", args=[draft.pk]))
    assert response.status_code == 204
    draft.refresh_from_db()
    assert draft.state == "archived"


def test_publishing_supersedes_the_previous_version_instead_of_crashing(client, clean_ui_test_rows):
    """(semester, department, state) is unique: the old published row must be archived,
    not left for the constraint to reject — this failed with an IntegrityError first."""
    first = TimetableVersion.objects.create(semester="UITEST2", department="UITEST2", state="published")
    second = TimetableVersion.objects.create(semester="UITEST2", department="UITEST2", state="draft")
    response = client.post(reverse("ui:publish", args=[second.pk]))
    assert response.status_code == 204
    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.state, second.state) == ("archived", "published")


def test_export_csv_downloads_a_real_timetable(client):
    response = client.get(reverse("ui:export_csv"))
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    lines = response.content.decode().splitlines()
    assert lines[0] == "session,day,start,end,room,version"
    assert len(lines) > 1, "seeded sessions must produce rows, not headers only"
    assert any("S1" in line and "R101" in line for line in lines[1:]), "dept seed sessions must appear in CSV"
    # The seed's demo published version carries a real snapshot, so PDF/ICS
    # export it (published-only formats; no snapshot means a clear message).
    pdf = client.get(reverse("ui:export_pdf"))
    assert pdf["Content-Type"].startswith("text/html")
    assert "<table>" in pdf.content.decode() and "2026-ODD/CSE" in pdf.content.decode()
    ics = client.get(reverse("ui:export_ics"))
    assert ics["Content-Type"].startswith("text/calendar")
    assert "BEGIN:VCALENDAR" in ics.content.decode()


def test_publish_persists_assignments_and_exports_read_the_snapshot(client, clean_ui_test_rows):
    """S11 gap closed: publishing solves once and stores the rows; every export
    then reads the saved snapshot instead of re-solving the current DB state."""
    draft = TimetableVersion.objects.create(semester="UITEST3", department="UITEST3", state="draft")
    assert client.post(reverse("ui:publish", args=[draft.pk])).status_code == 204
    draft.refresh_from_db()
    assert draft.state == "published"
    saved = list(draft.assignments.all())
    assert saved, "publishing must persist the solver's assignments"
    assert len(saved) >= 2, f"expected at least 2 assignments, got {len(saved)}"

    csv_rows = client.get(reverse("ui:export_csv")).content.decode().splitlines()
    assert any("S1" in row and "Mon" in row for row in csv_rows[1:]), csv_rows

    ics = client.get(reverse("ui:export_ics"))
    assert ics["Content-Type"].startswith("text/calendar")
    ics_text = ics.content.decode()
    assert "BEGIN:VCALENDAR" in ics_text and "RRULE:FREQ=WEEKLY" in ics_text
    assert ics_text.count("BEGIN:VEVENT") == len(saved)

    pdf = client.get(reverse("ui:export_pdf"))
    assert pdf["Content-Type"].startswith("text/html")
    pdf_text = pdf.content.decode()
    assert "<table>" in pdf_text and "UITEST3/UITEST3" in pdf_text

    # The snapshot survives archiving: history exports what was published.
    assert client.post(reverse("ui:archive", args=[draft.pk])).status_code == 204
    assert draft.assignments.count() == len(saved)


def test_a_session_cannot_be_created_with_no_sections(client):
    response = client.post(reverse("ui:sessions"), {"course": "UITEST-NOSECT", "duration_min": 60, "section_ids": ""})
    assert "Session not created" in response.content.decode()
    assert not Session.objects.filter(course="UITEST-NOSECT").exists()
