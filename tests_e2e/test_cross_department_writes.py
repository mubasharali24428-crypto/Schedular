"""H-2: the read side was department-scoped, the write side was not.

`publish_version`, `archive_version`, `delete_session`, `delete_section`,
`delete_room`, `delete_room_window` and `set_room_features` took only a pk, so a
CSE HOD could publish, archive or delete a MECH row. A hidden row must answer
exactly like a missing one (404), never "403 for a row you can see exists".

The positive controls matter as much as the refusals: a guard that rejects
everyone is a different bug.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from scheduler.models import Room, Session
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.models_windows import RoomWindow

PASSWORD = "Cross-Dept-2026!"


@pytest.fixture
def cse_hod(db):
    group, _ = Group.objects.get_or_create(name="hod")
    user = User.objects.create_user("zz-cse-hod", password=PASSWORD)
    user.groups.add(group)
    AppUser.objects.create(user=user, name="zz-cse-hod", role="hod", department="CSE")
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture
def mech_rows(db):
    version = TimetableVersion.objects.create(semester="ZZ-MECH-TERM", department="MECH",
                                              state="draft")
    section = Section.objects.create(code="ZZM-S1", semester="ZZ-MECH-TERM", department="MECH")
    room = Room.objects.create(code="ZZM-R1", capacity=40, type="theory", home_dept="MECH")
    window = RoomWindow.objects.create(room=room, days=[0], start="09:00", end="11:00",
                                       applies_to="MOCK:freshers")
    session = Session.objects.create(code="ZZM-SESS-1", course="ME-201 Mechanics",
                                     duration_min=90, section_ids=["ZZM-S1"], combined_strength=40,
                                     required_room_type="theory", dept="MECH")
    yield {"version": version, "section": section, "room": room, "window": window,
           "session": session}
    Session.objects.filter(code="ZZM-SESS-1").delete()
    RoomWindow.objects.filter(pk=window.pk).delete()
    room.delete()
    section.delete()
    if version.state != "archived":
        version.state = "archived"
        version.save(update_fields=["state"])
    version.delete()


@pytest.fixture
def cse_rows(db):
    room = Room.objects.create(code="ZZC-R1", capacity=40, type="theory", home_dept="CSE")
    session = Session.objects.create(code="ZZC-SESS-1", course="CS-110 FCP",
                                     duration_min=90, section_ids=["ZZC-S1"], combined_strength=40,
                                     required_room_type="theory", dept="CSE")
    yield {"room": room, "session": session}
    Session.objects.filter(code="ZZC-SESS-1").delete()
    room.delete()


# --- refusals (the H-2 exploit) ----------------------------------------------

def test_hod_cannot_publish_another_departments_version(cse_hod, mech_rows):
    response = cse_hod.post(reverse("ui:publish", args=[mech_rows["version"].pk]))
    assert response.status_code == 404
    mech_rows["version"].refresh_from_db()
    assert mech_rows["version"].state == "draft"


def test_hod_cannot_archive_another_departments_version(cse_hod, mech_rows):
    response = cse_hod.post(reverse("ui:archive", args=[mech_rows["version"].pk]))
    assert response.status_code == 404
    mech_rows["version"].refresh_from_db()
    assert mech_rows["version"].state == "draft"


def test_hod_cannot_delete_another_departments_session(cse_hod, mech_rows):
    response = cse_hod.post(reverse("ui:session_delete", args=[mech_rows["session"].pk]))
    assert response.status_code == 404
    assert Session.objects.filter(code="ZZM-SESS-1").exists()


def test_hod_cannot_delete_another_departments_section(cse_hod, mech_rows):
    response = cse_hod.post(reverse("ui:section_delete", args=[mech_rows["section"].pk]))
    assert response.status_code == 404
    assert Section.objects.filter(code="ZZM-S1").exists()


def test_hod_cannot_delete_another_departments_room_or_window(cse_hod, mech_rows):
    assert cse_hod.post(reverse("ui:room_delete", args=[mech_rows["room"].pk])).status_code == 404
    assert cse_hod.post(reverse("ui:window_delete", args=[mech_rows["window"].pk])).status_code == 404
    assert Room.objects.filter(code="ZZM-R1").exists()
    assert RoomWindow.objects.filter(pk=mech_rows["window"].pk).exists()


def test_hod_cannot_edit_another_departments_room_features(cse_hod, mech_rows):
    response = cse_hod.post(reverse("ui:room_features", args=[mech_rows["room"].pk]),
                            {"features": "projector"})
    assert response.status_code == 404
    mech_rows["room"].refresh_from_db()
    assert mech_rows["room"].features == []


# --- positive controls -------------------------------------------------------

def test_hod_still_edits_their_own_department(cse_hod, cse_rows):
    response = cse_hod.post(reverse("ui:session_delete", args=[cse_rows["session"].pk]))
    print("DEBUG-BODY", response.content.decode()[:200])
    assert response.status_code == 200
    assert not Session.objects.filter(code="ZZC-SESS-1").exists()


def test_hod_still_sets_features_on_their_own_room(cse_hod, cse_rows):
    response = cse_hod.post(reverse("ui:room_features", args=[cse_rows["room"].pk]),
                            {"features": "projector"})
    assert response.status_code == 200
    cse_rows["room"].refresh_from_db()
    assert cse_rows["room"].features == ["projector"]
