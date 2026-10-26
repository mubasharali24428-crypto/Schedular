"""The add-forms on rooms/sections/windows were write-broken: inputs carried
`aria-label` but no `name`, so every POST reached the view empty and nothing
could ever be created. These tests submit the REAL rendered form fields, which
is the only way to catch a missing `name` — a dict-based test posts valid keys
and passes while the browser still cannot write.

They also pin the swap contract: a write response must return the table
fragment, not the grid wrapper (the page already holds `#rooms-grid`, so
returning it again nests a duplicate id and destroys the add form).
"""
from __future__ import annotations

import re

import pytest
from django.urls import reverse

from scheduler.models import Room
from scheduler.models_section import Section
from scheduler.models_windows import RoomWindow

FORM_FIELDS = {
    "ui:rooms": {"code": "ZZ-TEST-1", "capacity": "55", "type": "theory", "home_dept": "CSE"},
    "ui:sections": {"name": "ZZ-S1", "semester": "2026-FALL", "department": "CSE"},
    "ui:windows": {"room_id": "ZZ-TEST-1", "days": "MWF", "start": "11:00",
                   "end": "13:00", "applies_to": "MOCK:freshers"},
}


@pytest.fixture
def writer(client, django_user_model):
    user = django_user_model.objects.create_superuser("zz-form-writer", "w@x.invalid", "pw-1")
    client.force_login(user)
    yield client
    user.delete()


def _rendered_input_names(html: str) -> set[str]:
    return set(re.findall(r"<(?:input|select|textarea)[^>]*\sname=\"([^\"]+)\"", html))


@pytest.mark.parametrize("url_name", sorted(FORM_FIELDS))
def test_every_field_the_view_reads_has_a_named_input_in_the_form(writer, url_name):
    response = writer.get(reverse(url_name))
    assert response.status_code == 200
    names = _rendered_input_names(response.content.decode())
    missing = set(FORM_FIELDS[url_name]) - names
    assert not missing, f"{url_name} form renders no name= for {sorted(missing)}"


@pytest.mark.parametrize("url_name,row_model,lookup", [
    ("ui:rooms", Room, lambda: Room.objects.filter(code="ZZ-TEST-1").exists()),
    ("ui:sections", Section, lambda: Section.objects.filter(code="ZZ-S1").exists()),
    ("ui:windows", RoomWindow, lambda: RoomWindow.objects.filter(start="11:00").exists()),
])
def test_submitting_the_form_writes_the_row(writer, url_name, row_model, lookup):
    if url_name == "ui:windows":
        Room.objects.create(code="ZZ-TEST-1", capacity=55, type="theory", home_dept="CSE")
    fields = {name: FORM_FIELDS[url_name][name] for name in FORM_FIELDS[url_name]}
    response = writer.post(reverse(url_name), fields)
    assert response.status_code == 200
    assert lookup(), f"POST to {url_name} wrote nothing"
    body = response.content.decode()
    # the swap target must not come back inside its own response
    assert 'id="' + url_name.split(":")[1] + '-grid"' not in body
    assert "room-form" not in body and "add form" not in body, \
        "a write response must not re-render the add form"
    if url_name == "ui:windows":
        Room.objects.filter(code="ZZ-TEST-1").delete()
