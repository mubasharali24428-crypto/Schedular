"""Assistant thread lifecycle: search, pagination, archived restore/delete."""
from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from scheduler.models_ai_conversation import Conversation
from scheduler.models_audit import AuditLog
from scheduler.models_llm import LLMCredential

pytestmark = pytest.mark.django_db


@pytest.fixture
def user():
    return User.objects.create_superuser("thread-admin", password="test")


@pytest.fixture
def client(user):
    LLMCredential.objects.create(user=user, label="Default", provider="openai",
                                 model="m", api_key="", is_default=True)
    client = Client()
    client.force_login(user)
    return client


def _threads(user, count, *, archived=False):
    base = timezone.now()
    rows = []
    for index in range(1, count + 1):
        row = Conversation.objects.create(
            user=user, title=f"Thread {index:02d}", archived=archived)
        # auto_now gives every row a distinct-enough stamp in production, but
        # sequential test creates can tie; pin the order the assertions expect.
        Conversation.objects.filter(pk=row.pk).update(
            updated_at=base + timedelta(seconds=index))
        rows.append(row)
    return rows


def test_recent_threads_are_paginated(client, user):
    _threads(user, 25)
    first = client.get("/assistant/")
    assert len(first.context["threads"]) == 20
    assert first.context["thread_page"].paginator.num_pages == 2
    assert "Next →" in first.content.decode()

    second = client.get("/assistant/?page=2")
    assert len(second.context["threads"]) == 5
    assert "Thread 01" in second.content.decode()
    assert "← Previous" in second.content.decode()


def test_search_filters_threads_and_resets_to_page_one(client, user):
    _threads(user, 25)
    response = client.get("/assistant/?q=Thread+07")
    assert [thread.title for thread in response.context["threads"]] == ["Thread 07"]
    assert response.context["thread_query"] == "Thread 07"
    body = response.content.decode()
    assert "Thread 07" in body and "Thread 08" not in body


def test_search_with_no_match_says_so(client, user):
    _threads(user, 3)
    body = client.get("/assistant/?q=nothing-matches").content.decode()
    assert "No conversations match" in body


def test_search_and_archive_are_owner_scoped(client, user):
    other = User.objects.create_superuser("thread-other", password="test")
    _threads(other, 2)
    Conversation.objects.create(user=user, title="Archived only", archived=True)
    body = client.get("/assistant/").content.decode()
    assert "Thread 01" not in body, "another user's thread must never be listed"
    # The active list only shows the toggle count, not the archived titles.
    assert "Archived (1)" in body and "Archived only" not in body


def test_archived_view_lists_paginates_and_searches(client, user):
    Conversation.objects.create(user=user, title="Active one")  # must not leak in
    archived = _threads(user, 25, archived=True)

    first = client.get("/assistant/?archived=1")
    assert first.context["show_archived"] is True
    assert len(first.context["threads"]) == 20
    assert first.context["thread_page"].paginator.num_pages == 2
    body = first.content.decode()
    assert "Restore" in body and "New conversation" not in body
    assert "Active one" not in body, "the active list must not appear in archived view"

    second = client.get("/assistant/?archived=1&page=2")
    assert len(second.context["threads"]) == 5

    searched = client.get("/assistant/?archived=1&q=Thread+07")
    assert [t.title for t in searched.context["threads"]] == ["Thread 07"]
    assert len(archived) == 25


def test_archived_thread_page_is_not_openable(client, user):
    thread = _threads(user, 1, archived=True)[0]
    assert client.get(f"/assistant/{thread.pk}/").status_code == 404


def test_restore_archived_thread(client, user):
    thread = _threads(user, 1, archived=True)[0]
    response = client.post("/assistant/", {
        "action": "restore", "conversation": str(thread.pk)})
    assert response.status_code == 302
    thread.refresh_from_db()
    assert thread.archived is False
    assert AuditLog.objects.filter(action="restore", entity="Conversation",
                                   entity_id=str(thread.pk)).exists()


def test_delete_archived_thread_permanently(client, user):
    thread = _threads(user, 1, archived=True)[0]
    response = client.post("/assistant/", {
        "action": "delete_archived", "conversation": str(thread.pk)})
    assert response.status_code == 302
    assert not Conversation.objects.filter(pk=thread.pk).exists()


def test_foreign_archived_thread_cannot_be_restored(client, user):
    other = User.objects.create_superuser("thread-intruder", password="test")
    foreign = Conversation.objects.create(user=other, title="Private", archived=True)
    response = client.post("/assistant/", {
        "action": "restore", "conversation": str(foreign.pk)}, follow=True)
    assert "Conversation not found." in response.content.decode()
    foreign.refresh_from_db()
    assert foreign.archived is True


def test_active_thread_is_not_in_the_archived_actions(client, user):
    active = _threads(user, 1)[0]
    response = client.post("/assistant/", {
        "action": "restore", "conversation": str(active.pk)}, follow=True)
    assert "Conversation not found." in response.content.decode()
    active.refresh_from_db()
    assert active.archived is False
