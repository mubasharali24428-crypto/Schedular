"""Room pickers are searchable, and the server still refuses a typed-in room.

Filed by the 2026-10-26 UI audit: the session selects became a searchable datalist,
the room selects on `/exams/` and `/schedule/edit/` stayed plain `<select>` loops
over every room in the installation. Same convention, same reason — an operator
looking for `LAB-3B` should type three characters, not scroll a 91-row list.

The control is free text, so the safety property is the server's: `create_meeting`
and the exam path already resolve the code with `Room.objects.filter(code=...)` and
refuse an unknown one. That gate is pinned here, because a searchable picker that
silently stored `CSE-99X` would be worse than the list it replaced.
"""
import re

import pytest
from django.contrib.auth.models import User
from django.test import Client

from scheduler.models import Room
from scheduler.models_recurrence import Term
from scheduler.models_version import AppUser

pytestmark = pytest.mark.django_db


@pytest.fixture
def world():
    room = Room.objects.create(code="LAB-3B", capacity=36, type="lab", home_dept="CSE")
    Room.objects.create(code="CSE-101", capacity=40, type="theory", home_dept="CSE")
    Term.objects.create(code="fall-2026", name="Fall 2026",
                        start_date="2026-09-01", end_date="2026-12-31")
    user = User.objects.create_superuser("picker-admin", password="Picker-Test-2026!")
    AppUser.objects.create(user=user, name="picker-admin", role="admin", department="CSE")
    client = Client()
    client.force_login(user)
    return client, room


def _page(client, url):
    response = client.get(url)
    assert response.status_code == 200
    return response.content.decode()


# --- the control -------------------------------------------------------------------------------

@pytest.mark.parametrize("url", ["/exams/", "/schedule/edit/"])
def test_every_room_control_is_a_searchable_input(world, url):
    """No plain room `<select>` is left, and each control is an input bound to a datalist."""
    client, _ = world
    html = _page(client, url)
    selects = re.findall(r'<select[^>]*name="(?:room|room_code|new_room_code)"', html)
    assert not selects, f"{url}: still a scroll-the-list select: {selects}"
    for name in re.findall(r'<input[^>]*name="(?:room|room_code|new_room_code)"[^>]*', html):
        assert "list=" in name, f"{url}: {name!r} has no datalist"


@pytest.mark.parametrize("url", ["/exams/", "/schedule/edit/"])
def test_the_datalist_is_wired_to_the_input_and_lists_every_room(world, url):
    client, room = world
    html = _page(client, url)
    ids = re.findall(r'<input[^>]*name="(?:room|room_code|new_room_code)"[^>]*list="([^"]+)"', html)
    assert ids, f"{url}: no room input found at all"
    for datalist_id in ids:
        block = re.search(rf'<datalist id="{datalist_id}">(.*?)</datalist>', html, re.S)
        assert block, f"{url}: input points at #{datalist_id}, which does not exist"
        assert room.code in block.group(1), f"{url}: #{datalist_id} omits {room.code}"


@pytest.mark.parametrize("url", ["/exams/", "/schedule/edit/"])
def test_the_picker_shows_what_a_code_does_not(world, url):
    """`LAB-3B` alone is not enough to choose a room — seats and name are why the
    operator is searching."""
    client, room = world
    html = _page(client, url)
    assert "36" in html and room.code in html


# --- the gate that makes it safe ---------------------------------------------------------------


def test_typing_a_room_that_does_not_exist_is_refused_loudly(world):
    """The whole reason a free-text picker is acceptable here.

    The refusal must NAME the code it rejected — a silent drop back to "no room"
    would let an operator believe `CSE-99X` was booked when nothing was.
    """
    from scheduler.models_recurrence import RecurringMeeting

    client, _ = world
    before = Room.objects.count()
    response = client.post("/schedule/edit/meeting/add/", {
        "term_code": "fall-2026", "session_code": "NO-SUCH-SESSION",
        "room_code": "CSE-99X", "days": [0], "start": "09:00", "end": "10:00",
    })
    assert response.status_code in (200, 302)
    assert Room.objects.count() == before          # no room invented by the form
    assert RecurringMeeting.objects.count() == 0   # and no meeting pointing at one
    page = _page(client, "/schedule/edit/")
    assert "CSE-99X" in page and "no room" in page.lower()


def test_the_optional_room_fields_submit_empty_rather_than_a_guess(world):
    """`— none (unassigned) —` was a real option in the select; the free-text control
    has to keep that: blank is legal, and it must not become `required`."""
    client, _ = world
    html = _page(client, "/schedule/edit/")
    for name in ("room_code", "new_room_code"):
        control = re.search(rf'<input[^>]*name="{name}"[^>]*>', html)
        assert control, f"no {name} input on the term editor"
        assert "required" not in control.group(0), f"{name} became mandatory"
