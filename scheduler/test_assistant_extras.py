"""Assistant extras: explicit snapshot context, model choice, thread lifecycle."""
from unittest.mock import patch

import pytest
from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from scheduler import services
from scheduler.models_ai_conversation import Conversation, ConversationMessage
from scheduler.models_assignments import Assignment
from scheduler.models_llm import LLMCredential
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.models import Room, Session

pytestmark = pytest.mark.django_db


def published_week(department, *, session_code, course, day):
    Room.objects.get_or_create(code="R-1", defaults={"capacity": 40, "type": "theory"})
    Session.objects.get_or_create(code=session_code, defaults={
        "course": course, "duration_min": 60, "combined_strength": 20,
        "section_ids": ["SEC-1"], "dept": department,
    })
    version = TimetableVersion.objects.create(semester="F24", department=department)
    Assignment.objects.create(version=version, session_id=session_code, room_id="R-1",
                              day=day, start="09:00", end="10:00")
    version.state = "published"
    version.save(update_fields=["state"])
    return version


@pytest.fixture
def writer():
    cache.clear()
    user = User.objects.create_superuser("assistant-admin", password="test")
    LLMCredential.objects.create(user=user, label="Default", provider="openai",
                                 model="default-model", api_key="", is_default=True)
    client = Client()
    client.force_login(user)
    return client, user


def test_snapshot_is_explicit_and_becomes_a_visible_context_message(writer):
    client, user = writer
    today = timezone.localdate().weekday()
    published_week("CSE", session_code="CS-101", course="Intro CS", day=today)
    with patch("scheduler.views_ui_assistant.providers.complete", return_value="Advice") as complete, \
         patch("scheduler.views_ui_assistant.services.decrypt_llm_key", return_value="fake"):
        response = client.post("/assistant/", {"question": "What is today like?",
                                               "include_snapshot": "1"})
    assert response.status_code == 302
    prompt = complete.call_args.args[2]
    assert "SCHEDULE SNAPSHOT (read-only" in prompt
    assert "CS-101" in prompt and "Intro CS" in prompt
    conversation = Conversation.objects.get(user=user)
    assert list(conversation.messages.values_list("role", flat=True)) == [
        "system", "user", "assistant"]
    page = client.get(response.url).content.decode()
    assert "Context attached" in page
    assert "CS-101" in page


def test_without_the_toggle_no_schedule_data_is_sent(writer):
    client, user = writer
    published_week("CSE", session_code="CS-101", course="Intro CS", day=0)
    with patch("scheduler.views_ui_assistant.providers.complete", return_value="Advice") as complete, \
         patch("scheduler.views_ui_assistant.services.decrypt_llm_key", return_value="fake"):
        client.post("/assistant/", {"question": "Hello"})
    prompt = complete.call_args.args[2]
    assert "SCHEDULE SNAPSHOT" not in prompt
    conversation = Conversation.objects.get(user=user)
    assert list(conversation.messages.values_list("role", flat=True)) == ["user", "assistant"]


def test_snapshot_is_department_scoped(writer):
    _, user = writer
    hod = User.objects.create_user("dept-hod")
    hod.groups.add(Group.objects.create(name="hod"))
    AppUser.objects.create(user=hod, name="dept-hod", department="OWN")
    today = timezone.localdate().weekday()
    published_week("OWN", session_code="OWN-1", course="Own course", day=today)
    published_week("OTHER", session_code="OTHER-1", course="Other course", day=today)
    snapshot = services.assistant_snapshot(hod)
    assert "OWN-1" in snapshot
    assert "OTHER-1" not in snapshot and "Other course" not in snapshot


def test_model_picker_uses_the_selected_saved_key(writer):
    client, user = writer
    second = LLMCredential.objects.create(user=user, label="Second", provider="openai",
                                          model="second-model", api_key="")
    with patch("scheduler.views_ui_assistant.providers.complete", return_value="Advice") as complete, \
         patch("scheduler.views_ui_assistant.services.decrypt_llm_key", return_value="fake"):
        client.post("/assistant/", {"question": "Hello", "credential": str(second.pk)})
    assert complete.call_args.args[0].model == "second-model"


def test_foreign_credential_id_is_refused_without_a_provider_call(writer):
    client, _ = writer
    stranger = User.objects.create_user("stranger")
    foreign = LLMCredential.objects.create(user=stranger, label="Theirs", provider="openai",
                                           model="their-model", api_key="")
    with patch("scheduler.views_ui_assistant.providers.complete") as complete:
        response = client.post("/assistant/", {"question": "Hello",
                                               "credential": str(foreign.pk)})
    assert response.status_code == 200
    assert "Choose one of your saved models" in response.content.decode()
    assert not complete.called


def test_thread_rename_archive_delete_are_owner_scoped(writer):
    client, user = writer
    thread = Conversation.objects.create(user=user, title="Original")
    ConversationMessage.objects.create(conversation=thread, role="user", content="Q")
    ConversationMessage.objects.create(conversation=thread, role="assistant", content="A")

    renamed = client.post(f"/assistant/{thread.pk}/", {"action": "rename", "title": "  New title "})
    assert renamed.status_code == 302
    thread.refresh_from_db()
    assert thread.title == "New title"

    archived = client.post(f"/assistant/{thread.pk}/", {"action": "archive"})
    assert archived.status_code == 302
    assert client.get(f"/assistant/{thread.pk}/").status_code == 404
    thread.refresh_from_db()
    assert thread.archived

    other = Conversation.objects.create(user=user, title="Delete me")
    client.post(f"/assistant/{other.pk}/", {"action": "delete"})
    assert not Conversation.objects.filter(pk=other.pk).exists()


def test_foreign_thread_actions_are_404(writer):
    client, _ = writer
    stranger = User.objects.create_user("thread-owner")
    foreign = Conversation.objects.create(user=stranger, title="Private")
    for action in ("rename", "archive", "delete"):
        response = client.post(f"/assistant/{foreign.pk}/", {"action": action, "title": "x"})
        assert response.status_code == 404
    assert Conversation.objects.filter(pk=foreign.pk).exists()


def test_blank_rename_is_rejected(writer):
    client, user = writer
    thread = Conversation.objects.create(user=user, title="Keep me")
    response = client.post(f"/assistant/{thread.pk}/", {"action": "rename", "title": "   "},
                           follow=True)
    assert "title is required" in response.content.decode().lower()
    thread.refresh_from_db()
    assert thread.title == "Keep me"
