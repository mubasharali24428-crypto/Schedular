"""Pickers and badges must describe the stored data, not a snapshot of 2024.

Three defects of the same shape, all invisible while the demo data was small:
a semester/department dropdown listing semesters that do not exist (the view
treats the value as a free label, so a stale choice silently matches nothing),
a windows page permanently stamped "MOCK — EDITABLE" even once an OFFICIAL
window is recorded, and a POST-only endpoint answering a bare empty 405.
"""
from __future__ import annotations

import pytest
from django.urls import reverse

from scheduler.models import Room
from scheduler.models_recurrence import Term
from scheduler.models_version import TimetableVersion
from scheduler.models_windows import RoomWindow


@pytest.fixture
def world(db):
    term = Term.objects.create(code="spring-2027", name="Spring 2027",
                               start_date="2027-02-01", end_date="2027-05-21")
    version = TimetableVersion.objects.create(semester="2026-FALL", department="CSE",
                                              state="published")
    room = Room.objects.create(code="R-PICK-1", capacity=60, type="lab", home_dept="CSE")
    RoomWindow.objects.create(room=room, days=[0], start="11:00", end="14:00",
                              applies_to="MOCK:freshers", source="MOCK")
    official = RoomWindow.objects.create(room=room, days=[2], start="11:00", end="14:00",
                                         applies_to="OFFICIAL:lab-a", source="official",
                                         is_official=True)

    yield {"term": term, "version": version, "room": room, "official": official}
    RoomWindow.objects.filter(room=room).delete()
    room.delete()
    # D2: a published parent refuses deletion outright — archive, then remove.
    version.state = "archived"
    version.save(update_fields=["state"])
    version.delete()
    term.delete()


@pytest.fixture
def admin_client(client, django_user_model, world):
    user = django_user_model.objects.create_superuser("zz-picker", "p@x.invalid", "pw-1")
    client.force_login(user)
    yield client
    user.delete()


def test_list_filter_options_reads_the_database(admin_client):
    from scheduler.views_ui import list_filter_options
    options = list_filter_options()
    assert options["semesters"], "a stored semester must appear"
    assert "2026-FALL" in options["semesters"] and "Spring 2027" in options["semesters"]
    assert "CSE" in options["departments"]


def test_export_picker_offers_real_semesters_only(admin_client):
    body = admin_client.get(reverse("ui:export")).content.decode()
    assert "2026-FALL" in body
    assert "Fall 2024" not in body and "Spring 2025" not in body


def test_advanced_ai_picker_offers_real_departments(admin_client):
    body = admin_client.get(reverse("ui:advanced_ai_scheduling")).content.decode()
    assert "Fall 2024" not in body
    assert "CSE" in body


def test_windows_page_counts_provenance_per_row(admin_client, world):
    body = admin_client.get(reverse("ui:windows")).content.decode()
    assert "OFFICIAL" in body  # the one official row is visible as official
    assert "1 official · 1 mock" in body
    assert "MOCK — EDITABLE (no official timings recorded)" not in body


def test_windows_page_says_mock_while_nothing_is_official(admin_client, world):
    world["official"].delete()
    body = admin_client.get(reverse("ui:windows")).content.decode()
    assert "MOCK — EDITABLE (no official timings recorded)" in body


def test_profile_get_keeps_405_but_shows_the_way_home(admin_client):
    """The method contract is pinned elsewhere (test_settings_hub): a GET must not
    mutate. This pins the UX half: the 405 is a real page, not an empty body."""
    response = admin_client.get(reverse("ui:settings_profile"))
    assert response.status_code == 405
    body = response.content.decode()
    assert "POST only" in body and '/settings/' in body
