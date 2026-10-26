"""Settings hub: self-service profile/password and superuser account management."""
from unittest.mock import patch

import pytest
from django.contrib.auth import authenticate
from django.contrib.auth.models import Group, User
from django.test import Client

from scheduler.models_section import Section
from scheduler.models_token import ApiToken, hash_token
from scheduler.models_version import AppUser
from scheduler.security import role_of

pytestmark = pytest.mark.django_db


def make_user(username, *, superuser=False):
    factory = User.objects.create_superuser if superuser else User.objects.create_user
    return factory(username, password="test")


@pytest.fixture
def admin():
    return make_user("settings-admin", superuser=True)


@pytest.fixture
def teacher():
    return make_user("settings-teacher")


def test_anonymous_never_reads_settings():
    response = Client().get("/settings/")
    assert response.status_code == 302
    assert response.url.startswith("/accounts/login/")


def test_teacher_gets_profile_but_no_admin_cards(teacher):
    client = Client()
    client.force_login(teacher)
    response = client.get("/settings/")
    assert response.status_code == 200
    body = response.content.decode()
    assert "Your profile" in body
    assert "Feature flags" not in body
    assert "People &amp; roles" not in body


def test_profile_update_writes_name_and_email(teacher):
    client = Client()
    client.force_login(teacher)
    response = client.post("/settings/profile/",
                           {"name": "  Ayesha Khan ", "email": "ayesha@example.edu"})
    assert response.status_code == 302
    teacher.refresh_from_db()
    profile = AppUser.objects.get(user=teacher)
    assert profile.name == "Ayesha Khan"
    assert teacher.email == "ayesha@example.edu"
    # Department/role are never self-assigned.
    assert profile.department == ""
    assert profile.role == "teacher"


@pytest.mark.parametrize("payload", [
    {"name": "", "email": "ok@example.edu"},
    {"name": "Ayesha", "email": "not-an-email"},
], ids=["empty-name", "bad-email"])
def test_profile_validation_keeps_previous_values(teacher, payload):
    client = Client()
    client.force_login(teacher)
    response = client.post("/settings/profile/", payload, follow=True)
    assert response.status_code == 200
    assert "error" in response.content.decode().lower()
    assert not AppUser.objects.filter(user=teacher).exists()
    teacher.refresh_from_db()
    assert teacher.email == ""


def test_get_cannot_mutate_profile(teacher):
    client = Client()
    client.force_login(teacher)
    assert client.get("/settings/profile/").status_code == 405


def test_people_page_is_admin_only(teacher):
    client = Client()
    client.force_login(teacher)
    assert client.get("/settings/people/").status_code == 403


def test_admin_sees_roster_and_search(admin):
    make_user("roster-teacher")
    client = Client()
    client.force_login(admin)
    response = client.get("/settings/people/")
    assert response.status_code == 200
    assert "roster-teacher" in response.content.decode()
    filtered = client.get("/settings/people/?q=does-not-exist")
    assert "No accounts match" in filtered.content.decode()


def test_superuser_promotes_to_hod_and_assigns_department(admin):
    Section.objects.create(code="SEC-CSE", semester="F24", department="CSE")
    target = make_user("future-hod")
    client = Client()
    client.force_login(admin)
    response = client.post(f"/settings/people/{target.pk}/", {
        "name": "Future HOD", "role": "hod", "department": "CSE", "is_active": "1",
    })
    assert response.status_code == 302
    profile = AppUser.objects.get(user=target)
    assert (profile.name, profile.role, profile.department) == ("Future HOD", "hod", "CSE")
    assert target.groups.filter(name="hod").exists()
    target.refresh_from_db()
    assert role_of(target) == "hod"

    # Demotion removes the write group again.
    client.post(f"/settings/people/{target.pk}/", {
        "name": "Future HOD", "role": "teacher", "department": "CSE", "is_active": "1",
    })
    assert not target.groups.filter(name__in=("hod", "admin")).exists()
    target.refresh_from_db()
    assert role_of(target) == "teacher"


def test_unknown_department_is_rejected(admin):
    Section.objects.create(code="SEC-CSE", semester="F24", department="CSE")
    target = make_user("typo-target")
    client = Client()
    client.force_login(admin)
    response = client.post(f"/settings/people/{target.pk}/", {
        "name": "Typo", "role": "teacher", "department": "CS-E", "is_active": "1",
    }, follow=True)
    assert "Unknown department" in response.content.decode()
    assert not AppUser.objects.filter(user=target).exists()


def test_non_superuser_admin_cannot_change_accounts(admin):
    group = Group.objects.create(name="admin")
    watcher = make_user("group-admin")
    watcher.groups.add(group)
    target = make_user("protected-account")
    client = Client()
    client.force_login(watcher)
    response = client.post(f"/settings/people/{target.pk}/", {
        "name": "Hijacked", "role": "admin", "department": "", "is_active": "1",
    }, follow=True)
    assert "Only a superuser" in response.content.decode()
    assert not AppUser.objects.filter(user=target).exists()


def test_superuser_cannot_change_own_or_peer_superuser_role(admin):
    peer = make_user("peer-superuser", superuser=True)
    client = Client()
    client.force_login(admin)
    own = client.post(f"/settings/people/{admin.pk}/", {
        "name": "Self", "role": "teacher", "department": "", "is_active": "1",
    }, follow=True)
    assert "cannot change your own" in own.content.decode()
    other = client.post(f"/settings/people/{peer.pk}/", {
        "name": "Peer", "role": "teacher", "department": "", "is_active": "1",
    }, follow=True)
    assert "superuser always resolves to admin" in other.content.decode()
    peer.refresh_from_db()
    assert peer.is_superuser and peer.is_active


def test_password_change_page_and_real_change(teacher):
    client = Client()
    client.force_login(teacher)
    page = client.get("/accounts/password/")
    assert page.status_code == 200
    assert "Change password" in page.content.decode()

    weak = client.post("/accounts/password/", {
        "old_password": "test", "new_password1": "password", "new_password2": "password",
    })
    assert weak.status_code == 200
    assert authenticate(username=teacher.username, password="password") is None

    changed = client.post("/accounts/password/", {
        "old_password": "test",
        "new_password1": "Purple-Harbor-47",
        "new_password2": "Purple-Harbor-47",
    })
    assert changed.status_code == 302
    assert authenticate(username=teacher.username, password="Purple-Harbor-47") is not None


def test_superuser_mints_a_token_shown_once_and_stored_hashed(admin):
    client = Client()
    client.force_login(admin)
    response = client.post("/settings/tokens/", {
        "action": "mint", "label": "erp-sync", "scopes": ["read", "write"],
        "expires_days": "30",
    })
    assert response.status_code == 200
    plaintext = response.context["new_token"]
    assert plaintext.startswith("schd_")
    row = ApiToken.objects.get(label="erp-sync")
    assert row.token_hash == hash_token(plaintext)
    assert plaintext not in (row.token_hash,)
    assert row.has_scope("read") and row.has_scope("write")
    assert row.is_valid() and row.expires_at is not None

    # A later GET never re-renders the secret.
    page = client.get("/settings/tokens/")
    assert page.context["new_token"] is None
    assert plaintext not in page.content.decode()


def test_superuser_revokes_a_token(admin):
    client = Client()
    client.force_login(admin)
    row, _ = ApiToken.generate(label="old-sync", user=admin)
    response = client.post("/settings/tokens/", {"action": "revoke", "pk": str(row.pk)})
    assert response.status_code == 302
    row.refresh_from_db()
    assert row.revoked_at is not None and not row.is_valid()


def test_token_minting_requires_superuser():
    group = Group.objects.create(name="admin")
    watcher = make_user("token-watcher")
    watcher.groups.add(group)
    client = Client()
    client.force_login(watcher)
    assert client.get("/settings/tokens/").status_code == 200   # read-only list
    response = client.post("/settings/tokens/", {
        "action": "mint", "label": "sneaky", "scopes": ["read"],
    }, follow=True)
    assert "Only a superuser" in response.content.decode()
    assert not ApiToken.objects.filter(label="sneaky").exists()


def test_teacher_cannot_open_token_registry(teacher):
    client = Client()
    client.force_login(teacher)
    assert client.get("/settings/tokens/").status_code == 403


# --- account creation ---------------------------------------------------------

def test_superuser_creates_an_account_with_role_and_department(admin):
    Section.objects.create(code="SEC-CSE", semester="F24", department="CSE")
    client = Client()
    client.force_login(admin)
    response = client.post("/settings/people/new/", {
        "username": "new-hod", "name": "New HOD", "email": "hod@example.edu",
        "role": "hod", "department": "CSE", "password": "Purple-Harbor-47",
    }, follow=True)
    assert "created" in response.content.decode().lower()
    account = User.objects.get(username="new-hod")
    assert account.check_password("Purple-Harbor-47")
    profile = AppUser.objects.get(user=account)
    assert (profile.role, profile.department, profile.name) == ("hod", "CSE", "New HOD")
    assert account.groups.filter(name="hod").exists()


def test_account_creation_validates_password_and_duplicates(admin):
    make_user("taken-user")
    client = Client()
    client.force_login(admin)
    weak = client.post("/settings/people/new/", {
        "username": "weak-user", "name": "Weak", "role": "teacher", "password": "password",
    }, follow=True)
    assert "too common" in weak.content.decode().lower() or "error" in weak.content.decode().lower()
    assert not User.objects.filter(username="weak-user").exists()
    duplicate = client.post("/settings/people/new/", {
        "username": "taken-user", "name": "Dup", "role": "teacher",
        "password": "Purple-Harbor-47",
    }, follow=True)
    assert "already taken" in duplicate.content.decode()


def test_non_superuser_admin_cannot_create_accounts():
    watcher = make_user("create-watcher")
    watcher.groups.add(Group.objects.get_or_create(name="admin")[0])
    client = Client()
    client.force_login(watcher)
    response = client.post("/settings/people/new/", {
        "username": "sneaky-user", "name": "Sneaky", "role": "teacher",
        "password": "Purple-Harbor-47",
    }, follow=True)
    assert "Only a superuser" in response.content.decode()
    assert not User.objects.filter(username="sneaky-user").exists()


# --- webhook endpoints --------------------------------------------------------

def test_superuser_can_create_edit_and_delete_a_webhook(admin):
    client = Client()
    client.force_login(admin)
    with patch("scheduler.services.validate_url", return_value="https://hooks.example.edu/scheduler"):
        created = client.post("/settings/webhooks/", {
            "action": "save", "label": "ERP listener",
            "url": "https://hooks.example.edu/scheduler", "active": "1",
        })
    assert created.status_code == 302
    from scheduler.models_notify import WebhookEndpoint
    endpoint = WebhookEndpoint.objects.get(label="ERP listener")
    assert endpoint.active
    with patch("scheduler.services.validate_url", return_value="https://hooks.example.edu/v2"):
        client.post("/settings/webhooks/", {
            "action": "save", "pk": str(endpoint.pk), "label": "ERP v2",
            "url": "https://hooks.example.edu/v2",
        })
    endpoint.refresh_from_db()
    assert endpoint.label == "ERP v2" and not endpoint.active
    client.post("/settings/webhooks/", {"action": "delete", "pk": str(endpoint.pk)})
    assert not WebhookEndpoint.objects.filter(pk=endpoint.pk).exists()


def test_webhook_url_policy_is_enforced(admin):
    from ai.netguard import UrlNotAllowed

    client = Client()
    client.force_login(admin)
    with patch("scheduler.services.validate_url", side_effect=UrlNotAllowed("private address")):
        response = client.post("/settings/webhooks/", {
            "action": "save", "label": "bad", "url": "https://10.0.0.5/hook", "active": "1",
        }, follow=True)
    assert "not allowed" in response.content.decode().lower()
    from scheduler.models_notify import WebhookEndpoint
    assert not WebhookEndpoint.objects.filter(label="bad").exists()


def test_webhook_writes_are_superuser_only():
    watcher = make_user("hook-watcher")
    watcher.groups.add(Group.objects.get_or_create(name="admin")[0])
    client = Client()
    client.force_login(watcher)
    assert client.get("/settings/webhooks/").status_code == 200
    response = client.post("/settings/webhooks/", {
        "action": "save", "label": "sneaky", "url": "https://hooks.example.edu/x",
    }, follow=True)
    assert "Only a superuser" in response.content.decode()
    from scheduler.models_notify import WebhookEndpoint
    assert not WebhookEndpoint.objects.filter(label="sneaky").exists()


def test_teacher_cannot_open_webhook_registry(teacher):
    client = Client()
    client.force_login(teacher)
    assert client.get("/settings/webhooks/").status_code == 403


def _failed_delivery():
    import uuid

    from scheduler.models_publish import PublishEvent, WebhookDelivery
    from scheduler.models_version import TimetableVersion

    version = TimetableVersion.objects.create(semester="F24", department="CSE")
    event = PublishEvent.objects.create(version=version, event_id=uuid.uuid4(),
                                        payload={"version": version.pk})
    return WebhookDelivery.objects.create(
        event=event, delivery_id=uuid.uuid4(),
        url="https://hooks.example.edu/scheduler", ok=False,
        status_code=502, attempts=2, last_error="HTTP 502")


def test_webhook_outbox_lists_deliveries(admin):
    from scheduler.models_audit import AuditLog

    delivery = _failed_delivery()
    client = Client()
    client.force_login(admin)
    page = client.get("/settings/webhooks/").content.decode()
    assert delivery.url in page
    assert "HTTP 502" in page and "Failed" in page
    assert "Delivery outbox" in page
    assert AuditLog.objects.count() == 0


def test_superuser_can_replay_a_delivery_and_it_is_audited(admin):
    from scheduler.models_audit import AuditLog

    delivery = _failed_delivery()
    client = Client()
    client.force_login(admin)
    with patch("scheduler.services.redeliver", return_value=delivery) as replay:
        response = client.post("/settings/webhooks/", {
            "action": "replay", "delivery_id": str(delivery.pk)}, follow=True)
    assert response.status_code == 200
    replay.assert_called_once()
    assert "Replayed delivery" in response.content.decode()
    row = AuditLog.objects.get(action="webhook_replay")
    assert row.entity_id == str(delivery.pk)


def test_non_superuser_admin_cannot_replay_a_delivery():
    from scheduler import services
    from scheduler.models_audit import AuditLog

    delivery = _failed_delivery()
    watcher = make_user("webhook-watcher-2")
    watcher.groups.add(Group.objects.get_or_create(name="admin")[0])
    client = Client()
    client.force_login(watcher)
    with patch("scheduler.services.redeliver") as replay:
        response = client.post("/settings/webhooks/", {
            "action": "replay", "delivery_id": str(delivery.pk)}, follow=True)
    assert "Only a superuser" in response.content.decode()
    assert not replay.called
    assert not AuditLog.objects.filter(action="webhook_replay").exists()
    with pytest.raises(services.DomainError):
        services.replay_webhook_delivery(watcher, delivery.pk)


def test_replay_needs_a_real_delivery(admin):
    from scheduler import services

    with pytest.raises(services.DomainError, match="delivery not found"):
        services.replay_webhook_delivery(admin, 999999)
    with pytest.raises(services.DomainError, match="Choose a delivery"):
        services.replay_webhook_delivery(admin, "not-a-number")


# --- backup/retention status --------------------------------------------------

def test_admin_settings_show_backup_and_audit_status(admin):
    client = Client()
    client.force_login(admin)
    response = client.get("/settings/")
    assert response.status_code == 200
    backup = response.context["backup"]
    assert backup is not None
    assert set(backup) >= {"manifest", "last", "stale", "integrity", "files"}
    assert "Last verified backup" in response.content.decode()
    assert response.context["counts"]["audit_rows"] >= 0


def test_teacher_settings_do_not_expose_backup_status(teacher):
    client = Client()
    client.force_login(teacher)
    response = client.get("/settings/")
    assert response.status_code == 200
    assert response.context["backup"] is None
