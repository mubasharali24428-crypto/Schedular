"""M-1 — a room's ICS URL is a 365-day bearer credential, not room metadata.

`/rooms/` used to render one for every reader, so any signed-in account could
subscribe to any room's timetable (and re-share the link). Only a caller who may
write now sees the token; everyone else sees the row without it.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.urls import reverse

from scheduler.models import Room

pytestmark = pytest.mark.django_db


@pytest.fixture()
def room(db):
    return Room.objects.create(code="ICS-R1", capacity=40, type="theory", home_dept="CSE")


def _client_for(username: str, *, superuser: bool) -> Client:
    User.objects.filter(username=username).delete()
    user = (User.objects.create_superuser(username, password="Ics-Room-2026!")
            if superuser else User.objects.create_user(username, password="Ics-Room-2026!"))
    client = Client()
    client.force_login(user)
    return client


def test_writer_sees_the_room_feed_link(room):
    body = _client_for("ics-writer", superuser=True).get(reverse("ui:rooms_partial")).content.decode()
    assert "ICS-R1" in body and "/room/ics/" in body


def test_reader_does_not_receive_a_bearer_token(room):
    body = _client_for("ics-reader", superuser=False).get(reverse("ui:rooms_partial")).content.decode()
    assert "ICS-R1" in body          # the row is still readable
    assert "/room/ics/" not in body  # the token is not
