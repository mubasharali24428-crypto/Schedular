"""Archived-conversation retention: dry-run default, active threads untouched."""
from __future__ import annotations

import io
from datetime import timedelta

import pytest
from django.contrib.auth.models import User
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client
from django.utils import timezone

from scheduler import services
from scheduler.models_ai_conversation import Conversation
from scheduler.models_audit import AuditLog

pytestmark = pytest.mark.django_db


@pytest.fixture
def user():
    return User.objects.create_superuser("retention-admin", password="test")


def _thread(user, title, *, archived, age_days):
    row = Conversation.objects.create(user=user, title=title, archived=archived)
    Conversation.objects.filter(pk=row.pk).update(
        updated_at=timezone.now() - timedelta(days=age_days))
    return row


def test_dry_run_reports_only_old_archived_threads(user):
    old_archived = _thread(user, "old archived", archived=True, age_days=120)
    recent_archived = _thread(user, "recent archived", archived=True, age_days=10)
    old_active = _thread(user, "old active", archived=False, age_days=120)

    result = services.prune_conversations(90)
    assert result["dry_run"] is True
    assert result["count"] == 1 and result["deleted"] == 0
    assert result["oldest"] is not None
    for row in (old_archived, recent_archived, old_active):
        assert Conversation.objects.filter(pk=row.pk).exists()


def test_confirm_deletes_only_expired_archived_threads(user):
    old_archived = _thread(user, "old archived", archived=True, age_days=120)
    recent_archived = _thread(user, "recent archived", archived=True, age_days=10)
    old_active = _thread(user, "old active", archived=False, age_days=120)

    result = services.prune_conversations(90, confirm=True)
    assert result["deleted"] == 1
    assert not Conversation.objects.filter(pk=old_archived.pk).exists()
    assert Conversation.objects.filter(pk=recent_archived.pk).exists()
    assert Conversation.objects.filter(pk=old_active.pk).exists()
    audit = AuditLog.objects.get(action="delete", entity="Conversation")
    assert audit.entity_id == str(old_archived.pk)
    assert "retention 90d" in audit.note


def test_zero_or_negative_retention_is_refused(user):
    for days in (0, -1):
        with pytest.raises(services.DomainError, match="at least 1 day"):
            services.prune_conversations(days, confirm=True)
    with pytest.raises(services.DomainError, match="whole number"):
        services.prune_conversations("soon", confirm=True)


def test_command_requires_days_when_the_setting_is_disabled(settings, user):
    settings.SCHED_CONVERSATION_RETENTION_DAYS = 0
    with pytest.raises(CommandError, match="Retention is disabled"):
        call_command("prune_conversations", stdout=io.StringIO())


def test_command_defaults_to_dry_run_and_can_confirm(settings, user):
    settings.SCHED_CONVERSATION_RETENTION_DAYS = 30
    thread = _thread(user, "expired", archived=True, age_days=60)

    out = io.StringIO()
    call_command("prune_conversations", stdout=out)
    assert "DRY RUN" in out.getvalue() and "Re-run with --confirm" in out.getvalue()
    assert Conversation.objects.filter(pk=thread.pk).exists()

    out = io.StringIO()
    call_command("prune_conversations", "--confirm", stdout=out)
    assert "Deleted 1 archived conversation" in out.getvalue()
    assert not Conversation.objects.filter(pk=thread.pk).exists()


def test_settings_card_shows_the_policy(settings, user):
    settings.SCHED_CONVERSATION_RETENTION_DAYS = 0
    client = Client()
    client.force_login(user)
    body = client.get("/settings/").content.decode()
    assert "Assistant retention" in body and "Keep forever" in body

    settings.SCHED_CONVERSATION_RETENTION_DAYS = 30
    _thread(user, "expired", archived=True, age_days=60)
    body = client.get("/settings/").content.decode()
    assert "Archived &gt; 30d" in body and "1 eligible" in body
