"""Assistant visual view: renders engine specs, offers SVG/CSV download."""
from __future__ import annotations

import pytest
from django.contrib.auth.models import User
from django.test import Client

from scheduler.models import Room, Session
from scheduler.models_ai_conversation import Conversation, ConversationMessage
from scheduler.models_assignments import Assignment
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db


@pytest.fixture
def client():
    admin = User.objects.create_superuser("vis-admin", password="test")
    c = Client()
    c.force_login(admin)
    return c


def _publish_two_rooms():
    for code in ("R1", "R2"):
        Room.objects.get_or_create(code=code, defaults={"capacity": 40, "type": "theory"})
    version = TimetableVersion.objects.create(semester="F24", department="CSE")
    for i, room in enumerate(("R1", "R2")):
        Session.objects.create(code=f"CS-{i}", course=f"Course {i}", duration_min=60,
                               combined_strength=20, section_ids=["S-1"], dept="CSE")
        Assignment.objects.create(version=version, session_id=f"CS-{i}", room_id=room,
                                  day=i, start="09:00", end="10:00")
    version.state = "published"
    version.save(update_fields=["state"])


@pytest.mark.parametrize("kind,expect", [
    ("utilisation", "Room utilisation"),
    ("capacity", "Capacity balance"),
    ("clashes", "Clash summary"),
    ("grid", "Week grid"),
])
def test_visual_page_renders_each_kind(client, kind, expect):
    _publish_two_rooms()
    response = client.get(f"/assistant/visual/{kind}/")
    assert response.status_code == 200
    assert expect in response.content.decode()


def test_visual_csv_download(client):
    _publish_two_rooms()
    response = client.get("/assistant/visual/utilisation/?format=csv")
    assert response["Content-Type"] == "text/csv"
    assert "attachment" in response["Content-Disposition"]
    assert b"label,value,display" in response.content


def test_utilisation_threshold_from_query(client):
    _publish_two_rooms()
    body = client.get("/assistant/visual/utilisation/?q=rooms+under+50%25").content.decode()
    assert "under 50%" in body


def test_visual_svg_download(client):
    _publish_two_rooms()
    response = client.get("/assistant/visual/clashes/?format=svg")
    assert response["Content-Type"] == "image/svg+xml"
    assert response.content.startswith(b"<svg")


def test_grid_offers_csv_but_not_svg(client):
    _publish_two_rooms()
    body = client.get("/assistant/visual/grid/").content.decode()
    assert "Download CSV" in body and "Download SVG" not in body


def test_unknown_kind_is_404(client):
    assert client.get("/assistant/visual/pie/").status_code == 404


def test_nothing_published_says_so(client):
    response = client.get("/assistant/visual/utilisation/")
    assert "Nothing published yet" in response.content.decode()


def _conversation(admin, last_user_text):
    conv = Conversation.objects.create(user=admin, title="V")
    ConversationMessage.objects.create(conversation=conv, role="user",
                                       content=last_user_text)
    return conv


def test_visualise_toolbar_present_on_assistant(client):
    admin = User.objects.get(username="vis-admin")
    conv = _conversation(admin, "hello there")
    _publish_two_rooms()
    body = client.get(f"/assistant/{conv.pk}/").content.decode()
    assert "Visualise:" in body and "Utilisation" in body
    assert "Room utilisation" not in body          # no chart until asked


def test_in_chat_visual_attaches_on_ask(client):
    admin = User.objects.get(username="vis-admin")
    conv = _conversation(admin, "show me a utilisation chart")
    _publish_two_rooms()
    response = client.get(f"/assistant/{conv.pk}/")
    body = response.content.decode()
    assert response.context["turn_visual"] is not None
    assert "Room utilisation" in body and "<svg" in body


def test_export_conversation_as_markdown(client):
    admin = User.objects.get(username="vis-admin")
    conv = Conversation.objects.create(user=admin, title="My Thread")
    ConversationMessage.objects.create(conversation=conv, role="user", content="Hi there")
    ConversationMessage.objects.create(conversation=conv, role="assistant", content="Hello back")
    response = client.get(f"/assistant/{conv.pk}/export/")
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/markdown")
    assert "attachment" in response["Content-Disposition"]
    body = response.content.decode()
    assert "# My Thread" in body and "**You:**" in body and "Hello back" in body


def test_pin_chart_persists_into_history(client):
    admin = User.objects.get(username="vis-admin")
    conv = _conversation(admin, "show me a utilisation chart")
    _publish_two_rooms()
    client.post("/assistant/pin/", {"conversation": conv.pk, "kind": "utilisation"})
    assert ConversationMessage.objects.filter(
        conversation=conv, role="tool", tool_name="visual").exists()
    body = client.get(f"/assistant/{conv.pk}/").content.decode()
    assert "Room utilisation" in body and "<svg" in body


def test_pin_button_is_offered_on_an_asked_chart(client):
    admin = User.objects.get(username="vis-admin")
    conv = _conversation(admin, "show me a utilisation chart")
    _publish_two_rooms()
    assert "Pin to conversation" in client.get(f"/assistant/{conv.pk}/").content.decode()


def test_pin_foreign_conversation_is_404(client):
    other = User.objects.create_superuser("vis-other", password="test")
    foreign = Conversation.objects.create(user=other, title="Not yours")
    _publish_two_rooms()
    response = client.post("/assistant/pin/", {"conversation": foreign.pk, "kind": "utilisation"})
    assert response.status_code == 404
    assert not ConversationMessage.objects.filter(conversation=foreign).exists()

