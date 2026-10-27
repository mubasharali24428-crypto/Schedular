"""Assistant + engine bridge: questions get real engine facts and a chart.

The model is stubbed; what is under test is the wiring: engine result reaches
the prompt, the chart event reaches the browser, the artefact persists, and a
"generate" question stays a dry run.
"""
from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client

from scheduler.models import Room, Session
from scheduler.models_ai_conversation import Conversation, ConversationMessage
from scheduler.models_assignments import Assignment
from scheduler.models_llm import LLMCredential
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def admin():
    return User.objects.create_superuser("engine-admin", password="test")


@pytest.fixture
def credential(admin):
    return LLMCredential.objects.create(
        user=admin, label="Default", provider="openai", model="m",
        api_key="", is_default=True)


@pytest.fixture
def client(admin):
    client = Client()
    client.force_login(admin)
    return client


def _publish():
    for code in ("ER1", "ER2"):
        Room.objects.get_or_create(code=code, defaults={"capacity": 40, "type": "theory"})
    version = TimetableVersion.objects.create(semester="F24", department="CSE")
    for i, room in enumerate(("ER1", "ER2")):
        Session.objects.create(code=f"ER-{i}", course=f"Course {i}", duration_min=60,
                               combined_strength=20, section_ids=["S-1"], dept="CSE")
        Assignment.objects.create(version=version, session_id=f"ER-{i}", room_id=room,
                                  day=i, start="09:00", end="10:00")
    version.state = "published"
    version.save(update_fields=["state"])


def _stream(client, data):
    response = client.post("/assistant/stream/", data)
    body = b"".join(response.streaming_content).decode() if response.streaming else ""
    events = []
    for block in body.split("\n\n"):
        name, payload = "message", ""
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                payload += line[5:].strip()
        if payload:
            events.append((name, json.loads(payload)))
    return response, events


def test_stream_puts_engine_facts_in_prompt_and_persists_the_chart(client, admin, credential):
    _publish()
    seen = {}

    def fake_stream(cfg, system, user_turn, reasoning=False, cancel=None):
        seen["prompt"] = user_turn
        yield "The mean utilisation is in the chart."

    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.stream_complete", side_effect=fake_stream):
        response, events = _stream(client, {"question": "What is room utilisation like?"})

    assert response.status_code == 200
    assert "ENGINE RESULT" in seen["prompt"] and "F24/CSE" in seen["prompt"]
    assert "did NOT change the timetable" in seen["prompt"]
    kinds = [name for name, _ in events]
    assert "visual" in kinds and kinds[-1] == "done"
    visual = dict(events)["visual"]
    assert "Room utilisation" in visual["html"]

    row = ConversationMessage.objects.get(role="tool", tool_name="engine")
    payload = json.loads(row.content)
    assert payload["spec"]["kind"] == "bar"
    assert payload["label"] == "F24/CSE"


def test_generate_question_is_a_dry_run_through_the_view(client, admin, credential):
    Room.objects.create(code="ER9", capacity=40, type="theory")
    Session.objects.create(code="ER-S", course="Dry", duration_min=60,
                           combined_strength=20, section_ids=["S-9"], dept="CSE")
    versions, assignments = TimetableVersion.objects.count(), Assignment.objects.count()
    seen = {}

    def fake_stream(cfg, system, user_turn, reasoning=False, cancel=None):
        seen["prompt"] = user_turn
        yield "Dry run drafted."

    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.stream_complete", side_effect=fake_stream):
        _stream(client, {"question": "Generate a timetable for this week"})

    assert "dry run" in seen["prompt"]
    assert TimetableVersion.objects.count() == versions
    assert Assignment.objects.count() == assignments
    row = ConversationMessage.objects.get(role="tool", tool_name="engine")
    assert json.loads(row.content)["kind"] == "solve"


def test_thread_page_renders_the_persisted_engine_chart(client, admin):
    _publish()
    conv = Conversation.objects.create(user=admin, title="Thread")
    ConversationMessage.objects.create(conversation=conv, role="user",
                                       content="What is room utilisation like?")
    ConversationMessage.objects.create(conversation=conv, role="assistant",
                                       content="See the chart.")
    ConversationMessage.objects.create(
        conversation=conv, role="tool", tool_name="engine",
        content=json.dumps({"kind": "utilisation", "label": "F24/CSE", "summary": "x",
                            "spec": {"kind": "bar", "title": "Room utilisation",
                                     "subtitle": "2 of 2 rooms in use", "unit": "%",
                                     "rows": [{"label": "ER1", "value": 50,
                                               "display": "50%", "pct": 50}],
                                     "total": 1, "shown": 1}}))
    body = client.get(f"/assistant/{conv.pk}/").content.decode()
    assert "Room utilisation" in body and "<svg" in body


def test_plain_chat_carries_no_engine_context(client, admin, credential):
    _publish()
    seen = {}

    def fake_stream(cfg, system, user_turn, reasoning=False, cancel=None):
        seen["prompt"] = user_turn
        yield "Hello."

    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.stream_complete", side_effect=fake_stream):
        _stream(client, {"question": "How do I plan around an absence?"})

    assert "ENGINE RESULT" not in seen["prompt"]
    assert "DATA DIGEST" in seen["prompt"] and "ER1" in seen["prompt"]


def test_availability_question_streams_a_stat_chart(client, admin, credential):
    _publish()
    seen = {}

    def fake_stream(cfg, system, user_turn, reasoning=False, cancel=None):
        seen["prompt"] = user_turn
        yield "Two rooms are free in that slot."

    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.stream_complete", side_effect=fake_stream):
        _response, events = _stream(
            client, {"question": "Which rooms are free on Wednesday 11:00 am?"})

    assert "availability" in seen["prompt"] and "ER1" in seen["prompt"]
    visual = dict(events)["visual"]
    assert "Availability · Wed 11:00" in visual["html"]
    assert "Rooms free" in visual["html"]


def test_printable_schedule_view_renders_the_engine_table(client, admin):
    _publish()
    response = client.get("/assistant/availability/print/?from=0&to=2")
    assert response.status_code == 200
    body = response.content.decode()
    assert "Room availability" in body and "ER1" in body and "ER2" in body
    assert 'onclick="window.print()"' in body
    assert "Mon" in body and "Wed" in body
    assert "Seats" in body


def test_printable_schedule_view_is_writer_only(admin):
    from django.contrib.auth.models import Group

    teacher = User.objects.create_user("print-teacher", password="x")
    teacher.groups.add(Group.objects.get_or_create(name="teacher")[0])
    c = Client()
    c.force_login(teacher)
    assert c.get("/assistant/availability/print/").status_code == 403


def test_range_question_streams_a_chart_with_the_print_link(client, admin, credential):
    _publish()
    seen = {}

    def fake_stream(cfg, system, user_turn, reasoning=False, cancel=None):
        seen["prompt"] = user_turn
        yield "The printable schedule is ready."

    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.stream_complete", side_effect=fake_stream):
        _response, events = _stream(
            client,
            {"question": "generate a schedule of available rooms from monday to wednesday "
                         "so i can print it"})

    assert "print_url" in seen["prompt"]
    visual = dict(events)["visual"]
    assert "Open printable schedule" in visual["html"]
    assert "Availability · Mon–Wed" in visual["html"]
