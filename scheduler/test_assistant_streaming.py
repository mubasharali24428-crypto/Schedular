"""Assistant streaming + one-policy chat paths.

Covers the SSE view contract (token/done/cancelled/error), persistence rules,
the shared cooldown/budget/credential checks, and the deprecated JSON action.
Provider calls are stubs; nothing leaves the process.
"""
from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import Client

from ai import providers
from scheduler import chat_service
from scheduler.models import Room, Session
from scheduler.models_ai_conversation import Conversation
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
def user():
    return User.objects.create_superuser("stream-admin", password="test")


@pytest.fixture
def credential(user):
    return LLMCredential.objects.create(
        user=user, label="Default", provider="openai", model="m",
        api_key="", is_default=True)


@pytest.fixture
def client(user):
    client = Client()
    client.force_login(user)
    return client


def _stream(client, data):
    response = client.post("/assistant/stream/", data)
    body = b"".join(response.streaming_content).decode() if response.streaming else ""
    return response, body


def _events(body):
    parsed = []
    for block in body.split("\n\n"):
        name, data = "message", ""
        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data += line[5:].strip()
        if data:
            parsed.append((name, json.loads(data)))
    return parsed


def _tokens(events):
    return [payload["text"] for name, payload in events if name == "token"]


def test_stream_tokens_done_and_persistence(client, user, credential):
    def fake_stream(cfg, system, user_turn, reasoning=False, cancel=None):
        yield "Hello "
        yield "there"

    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.stream_complete", side_effect=fake_stream):
        response, body = _stream(client, {"question": "Hi"})

    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/event-stream")
    assert response["Cache-Control"] == "no-cache"
    assert response["X-Accel-Buffering"] == "no"
    events = _events(body)
    assert _tokens(events) == ["Hello ", "there"]
    done = [payload for name, payload in events if name == "done"]
    assert len(done) == 1 and done[0]["url"].startswith("/assistant/")
    conversation = Conversation.objects.get(pk=done[0]["conversation"])
    assert conversation.user_id == user.pk
    assert list(conversation.messages.values_list("role", flat=True)) == ["user", "assistant"]


def test_stream_cancel_saves_nothing(client, user, credential):
    flag = f"assistant-cancel:{user.pk}"

    def fake_stream(cfg, system, user_turn, reasoning=False, cancel=None):
        yield "partial"
        cache.set(flag, True)
        if cancel and cancel():
            return
        yield "never"

    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.stream_complete", side_effect=fake_stream):
        response, body = _stream(client, {"question": "Hi"})

    events = _events(body)
    assert _tokens(events) == ["partial"]
    assert [name for name, _ in events] == ["token", "cancelled"]
    assert not Conversation.objects.filter(user=user).exists()
    assert not cache.get(f"chat-busy:{user.pk}")


def test_stream_provider_error_is_an_event_and_saves_nothing(client, user, credential):
    def fake_stream(cfg, system, user_turn, reasoning=False, cancel=None):
        yield "half"
        raise providers.ProviderError("quota exceeded")

    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.stream_complete", side_effect=fake_stream):
        response, body = _stream(client, {"question": "Hi"})

    events = _events(body)
    assert _tokens(events) == ["half"]
    errors = [payload for name, payload in events if name == "error"]
    assert errors and "could not reply" in errors[0]["message"]
    assert not Conversation.objects.filter(user=user).exists()


def test_second_immediate_send_hits_the_shared_cooldown(client, user, credential):
    def fake_stream(cfg, system, user_turn, reasoning=False, cancel=None):
        yield "ok"

    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.stream_complete", side_effect=fake_stream):
        first, _ = _stream(client, {"question": "one"})
        second = client.post("/assistant/stream/", {"question": "two"})

    assert first.status_code == 200
    assert second.status_code == 400
    assert "wait a few seconds" in second.json()["error"].lower()


def test_stream_requires_a_credential(client):
    response = client.post("/assistant/stream/", {"question": "hi"})
    assert response.status_code == 400
    assert "Connect an AI key" in response.json()["error"]


def test_foreign_credential_is_refused(client, user):
    other = User.objects.create_superuser("stream-other", password="test")
    foreign = LLMCredential.objects.create(user=other, label="Other", provider="openai",
                                           model="m", api_key="")
    own = LLMCredential.objects.create(user=user, label="Mine", provider="openai",
                                       model="m", api_key="")
    response = client.post("/assistant/stream/", {
        "question": "hi", "credential": str(foreign.pk)})
    assert response.status_code == 400
    assert "saved models" in response.json()["error"]
    assert own.pk != foreign.pk


def test_daily_budget_is_enforced(settings, user, credential):
    settings.SCHED_LLM_DAILY_CALLS = 1
    chat_service.claim_send(user)
    cache.delete(f"assistant-send:{user.pk}")  # skip the cooldown, keep the budget
    with pytest.raises(chat_service.ChatError, match="Daily assistant limit"):
        chat_service.claim_send(user)


def test_question_limit_is_shared():
    with pytest.raises(chat_service.ChatError):
        chat_service.validate_question("")
    with pytest.raises(chat_service.ChatError):
        chat_service.validate_question("x" * (chat_service.MAX_QUESTION_CHARS + 1))
    assert chat_service.validate_question("  hi  ") == "hi"


def test_llm_keys_try_it_uses_the_shared_service(client, user, credential):
    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.complete", return_value="an answer"):
        response = client.post("/llm-keys/", {"action": "ask", "question": "hello"})
    assert response.status_code == 200
    assert response.context["answer"] == "an answer"
    assert not Conversation.objects.filter(user=user).exists(), "try-it is not a thread"


def test_llm_keys_try_it_rejects_an_overlong_question(client, user, credential):
    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.complete", return_value="never") as complete:
        response = client.post("/llm-keys/", {
            "action": "ask", "question": "x" * (chat_service.MAX_QUESTION_CHARS + 1)},
            follow=True)
    assert response.status_code == 200
    assert not complete.called
    assert "1–8,000 characters" in response.content.decode()


def test_legacy_chat_action_is_deprecated_but_works(client, user, credential):
    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("scheduler.views_ai.complete", return_value="hello"):
        response = client.post(
            "/ai/ai/", json.dumps({"action": "chat_with_ai", "question": "hi"}),
            content_type="application/json")
    assert response.status_code == 200
    assert response.json() == {"success": True, "response": "hello"}
    assert response["Deprecation"] == "true"
    assert '/assistant/' in response["Link"]
    assert not Conversation.objects.filter(user=user).exists()


def _publish_one_room():
    Room.objects.create(code="R1", capacity=40, type="theory")
    version = TimetableVersion.objects.create(semester="F24", department="CSE")
    Session.objects.create(code="CS-1", course="C", duration_min=60,
                           combined_strength=20, section_ids=["S-1"], dept="CSE")
    Assignment.objects.create(version=version, session_id="CS-1", room_id="R1",
                              day=0, start="09:00", end="10:00")
    version.state = "published"
    version.save(update_fields=["state"])


def test_stream_emits_visual_for_a_chart_request(client, user, credential):
    _publish_one_room()

    def fake_stream(cfg, system, user_turn, reasoning=False, cancel=None):
        yield "Here you go."

    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.stream_complete", side_effect=fake_stream):
        response, body = _stream(client, {"question": "show me a utilisation chart"})

    events = _events(body)
    visual = [payload for name, payload in events if name == "visual"]
    assert visual and "Room utilisation" in visual[0]["html"]
    assert "<svg" in visual[0]["html"]
    # visual arrives before done
    assert [n for n, _ in events].index("visual") < [n for n, _ in events].index("done")


def test_stream_has_no_visual_for_ordinary_chat(client, user, credential):
    _publish_one_room()

    def fake_stream(cfg, system, user_turn, reasoning=False, cancel=None):
        yield "Sure."

    with patch("scheduler.chat_service.services.decrypt_llm_key", return_value="fake"), \
         patch("ai.providers.stream_complete", side_effect=fake_stream):
        _response, body = _stream(client, {"question": "move CS101 to room R2"})

    assert "visual" not in [name for name, _ in _events(body)]
