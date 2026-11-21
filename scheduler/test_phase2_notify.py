"""Phase 2 — communication & trust: per-user notification preferences (2.2),
in-app inbox (2.1), publish diff notifications (2.3), change-request threads
(2.4), pending-request reminders (2.5), weekly digest (2.6) and the webhook
endpoint registry with backoff (2.7).

Service-level tests first (the dispatch contract), then the HTTP faces the
templates depend on.
"""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.management import call_command
from django.db import IntegrityError
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from scheduler import services, webhooks
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_notify import (
    Notification,
    NotificationPreference,
    WebhookEndpoint,
)
from scheduler.models_publish import PublishEvent, WebhookDelivery
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "P2-"
DEPT = PREFIX + "DEPT"
LOCMEM = "django.core.mail.backends.locmem.EmailBackend"
SMTP = {"EMAIL_BACKEND": LOCMEM, "EMAIL_HOST": "smtp.p2.test"}
MASTER_KEY = "p2-test-master-key-" + "x" * 40


def _outbox():
    mail.outbox = getattr(mail, "outbox", [])
    mail.outbox.clear()
    return mail.outbox


def _teacher_user(name, *, email=None, department="", role="teacher", username=None):
    user = User.objects.create_user(username or name, email=email)
    AppUser.objects.create(name=name, role=role, user=user, department=department)
    if role in ("admin", "hod"):
        user.groups.add(Group.objects.get_or_create(name=role)[0])
    return user


def _seed_term(*, teacher=None):
    """One room, two sessions (owned by `teacher` when given), a draft."""
    Room.objects.create(code=PREFIX + "R1", capacity=40, type="theory", home_dept=DEPT)
    Session.objects.create(code=PREFIX + "S1", course="P2 Algebra", duration_min=60,
                           combined_strength=20, section_ids=[PREFIX + "A"], teacher=teacher)
    Session.objects.create(code=PREFIX + "S2", course="P2 Physics", duration_min=60,
                           combined_strength=20, section_ids=[PREFIX + "B"], teacher=teacher)
    return TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                           department=DEPT, state="draft")


def _place(version, session_code, day=0, start="09:00", end="10:00", room=None):
    return Assignment.objects.create(version=version, session_id=session_code, day=day,
                                     start=start, end=end, room_id=room or (PREFIX + "R1"))


# --- 2.2: the per-user matrix -------------------------------------------------

def test_missing_matrix_row_means_all_channels_on():
    user = User.objects.create_user("p2-bare")
    assert services.notify_wants(user, "publish", "inapp") is True
    assert services.notify_wants(user, "publish", "email") is True


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_teacher_can_use_personal_notifications_and_thread_with_login_gate(thread_world):
    owner, _hod, change, _decider = thread_world
    stranger = _teacher_user("P2 Stranger", username="p2-production-stranger")
    own = Notification.objects.create(user=owner, event_type="publish", title="mine")
    other = Notification.objects.create(user=stranger, event_type="publish", title="theirs")
    client = Client()
    client.force_login(owner)
    assert client.post(reverse("ui:notifications"), {
        "action": "prefs", "inapp_publish": "on",
    }).status_code == 302
    assert NotificationPreference.objects.get(user=owner, event_type="publish").inapp
    for row in (own, other):
        assert client.post(reverse("ui:inbox"), {"action": "read", "id": row.pk}).status_code == 302
    own.refresh_from_db()
    other.refresh_from_db()
    assert own.read_at is not None and other.read_at is None
    assert client.post(reverse("ui:request_thread", args=[change.pk]), {
        "comment": "My reply under the production login gate",
    }).status_code == 302
    assert change.comments.filter(body__startswith="My reply").exists()
    client.force_login(stranger)
    assert client.post(reverse("ui:request_thread", args=[change.pk]), {
        "comment": "not my thread",
    }).status_code == 404
    assert client.post(reverse("ui:request_approve", args=[change.pk])).status_code == 403
    assert client.post(reverse("ui:sessions"), {}).status_code == 403
    assert not change.comments.filter(body="not my thread").exists()


@pytest.mark.parametrize("value", ["", "bad", "-1", str(2**80)])
def test_inbox_invalid_read_id_is_a_client_error(value):
    client = Client()
    client.force_login(User.objects.create_user("p2-bad-id"))
    assert client.post(reverse("ui:inbox"), {"action": "read", "id": value}).status_code == 400


def test_notification_failure_does_not_break_a_request_decision(thread_world, monkeypatch):
    _owner, _hod, change, decider = thread_world

    def unavailable(*args, **kwargs):
        raise IntegrityError("inbox unavailable")

    monkeypatch.setattr(Notification.objects, "create", unavailable)
    services.decide_change_request(decider, change.pk, "approved")
    change.refresh_from_db()
    assert change.status == "approved"
    assert change.comments.get().body == "Request approved."
    assert AuditLog.objects.filter(action="notify_failed").exists()


def test_teacher_lookup_includes_both_authorized_names_and_skips_disabled_accounts():
    display_match = _teacher_user("Shared Teacher", username="display-account")
    username_match = _teacher_user("Different Display", username="Shared Teacher")
    disabled = _teacher_user("Shared Teacher", username="disabled-account")
    User.objects.filter(pk=disabled.pk).update(is_active=False)
    assert {user.pk for user in services.users_for_teacher("Shared Teacher")} == {
        display_match.pk, username_match.pk,
    }


def test_publish_diff_and_digest_use_the_actual_substitute_teacher():
    _seed_term(teacher="Original Teacher")
    old = TimetableVersion.objects.create(semester="P2-SUB", department=DEPT, state="archived")
    new = TimetableVersion.objects.create(semester="P2-SUB", department=DEPT, state="draft")
    _place(old, PREFIX + "S1")
    row = _place(new, PREFIX + "S1")
    row.substitute_teacher = "Cover Teacher"
    row.save()
    diff = services.compute_publish_diff(old, new)
    assert len(diff["Original Teacher"]) == len(diff["Cover Teacher"]) == 1
    assert diff["Original Teacher"][0].startswith("dropped:")
    assert diff["Cover Teacher"][0].startswith("added:")
    assert set(services.digest_teachers(new)) == {"Cover Teacher"}


def test_comment_and_reminders_exclude_profiles_without_decision_permission(thread_world):
    owner, hod, change, _decider = thread_world
    wrong_dept = _teacher_user("Other HOD", role="hod", username="p2-wrong-hod", department="OTHER")
    fake_hod = _teacher_user("Unprivileged HOD", role="hod", username="p2-fake-hod", department=DEPT)
    fake_hod.groups.clear()  # stale profile role is not authorization
    services.add_change_request_comment(owner, change, "Please review")
    recipients = set(Notification.objects.filter(event_type="request_comment").values_list("user_id", flat=True))
    assert hod.pk in recipients
    assert not recipients.intersection({owner.pk, wrong_dept.pk, fake_hod.pk})
    from scheduler.models import ChangeRequest

    ChangeRequest.objects.filter(pk=change.pk).update(created_at=timezone.now() - timedelta(days=5))
    services.pending_request_reminders()
    assert not Notification.objects.filter(user__in=[wrong_dept, fake_hod], event_type="pending_reminder").exists()


@override_settings(SCHED_CREDENTIAL_KEY=MASTER_KEY, SCHED_WEBHOOK_URL="")
def test_interrupted_webhook_fanout_leaves_all_receivers_retryable(monkeypatch):
    _endpoint("https://first.test/hook")
    _endpoint("https://second.test/hook")
    event = PublishEvent.objects.create(version=_seed_term(), event_id=uuid.uuid4(), payload={})

    def interrupted(*args, **kwargs):
        assert event.deliveries.count() == 2
        raise RuntimeError("process interrupted between receivers")

    monkeypatch.setattr(services, "_fire_delivery", interrupted)
    with pytest.raises(RuntimeError, match="interrupted"):
        services.dispatch_publish_event(event)
    identities = set(event.deliveries.values_list("delivery_id", flat=True))
    seen = []
    monkeypatch.undo()
    monkeypatch.setattr(webhooks, "post_event", lambda body, **kwargs: (
        seen.append(kwargs["url"]) or True, 200, ""))
    call_command("webhook_retry", "--confirm")
    assert set(seen) == {"https://first.test/hook", "https://second.test/hook"}
    assert event.deliveries.filter(ok=True).count() == 2
    assert set(event.deliveries.values_list("delivery_id", flat=True)) == identities


@override_settings(**SMTP)
@pytest.mark.parametrize("opt_out", [False, True])
def test_publish_actor_email_honors_preferences_and_does_not_repeat_on_replay(opt_out):
    actor = User.objects.create_superuser("p2-publisher", email="publisher@example.test")
    if opt_out:
        NotificationPreference.objects.create(user=actor, event_type="publish", email=False)
    draft = _seed_term()
    _place(draft, PREFIX + "S1")
    client = Client()
    client.force_login(actor)
    outbox = _outbox()
    for _ in range(2):
        assert client.post(reverse("ui:publish", args=[draft.pk]),
                           HTTP_IDEMPOTENCY_KEY="p2-actor-publish").status_code == 204
    assert len(outbox) == (0 if opt_out else 1)


def test_reminder_claim_prevents_reentrant_sweep_duplicates(thread_world, monkeypatch):
    _owner, _hod, change, _decider = thread_world
    from scheduler.models import ChangeRequest

    ChangeRequest.objects.filter(pk=change.pk).update(created_at=timezone.now() - timedelta(days=5))
    send = services.fan_out
    calls = []

    def reentrant(*args, **kwargs):
        calls.append(args[0])
        assert services.pending_request_reminders()["nagged"] == []
        return send(*args, **kwargs)

    monkeypatch.setattr(services, "fan_out", reentrant)
    assert services.pending_request_reminders()["nagged"] == [change.pk]
    assert calls == ["pending_reminder"]


def test_disabled_reminders_do_not_consume_the_cooldown(thread_world):
    _owner, _hod, change, _decider = thread_world
    from scheduler.models import ChangeRequest

    ChangeRequest.objects.filter(pk=change.pk).update(created_at=timezone.now() - timedelta(days=5))
    with override_settings(NOTIFY_ON_REQUEST=False):
        assert services.pending_request_reminders()["nagged"] == []
    change.refresh_from_db()
    assert change.reminded_at is None
    assert services.pending_request_reminders()["nagged"] == [change.pk]


def test_matrix_row_pins_both_channels_for_one_event():
    user = User.objects.create_user("p2-pins")
    NotificationPreference.objects.create(user=user, event_type="publish",
                                          inapp=True, email=False)
    assert services.notify_wants(user, "publish", "inapp") is True
    assert services.notify_wants(user, "publish", "email") is False
    # other event types keep the all-on default
    assert services.notify_wants(user, "repair", "email") is True


def test_master_switch_kills_the_event_for_every_channel():
    user = User.objects.create_user("p2-master")
    with override_settings(NOTIFY_ON_PUBLISH=False):
        outcome = services.deliver_notification(
            user, "publish", title="t", email=("s", "b"))
    assert outcome == "skipped:master-off"
    assert not Notification.objects.filter(user=user).exists()


def test_unknown_event_type_is_refused_not_defaulted():
    user = User.objects.create_user("p2-bogus")
    assert services.deliver_notification(user, "bogus_kind", title="t") \
        == "skipped:master-off"
    assert not Notification.objects.filter(user=user).exists()


# --- 2.1: deliver / fan_out / the inbox ----------------------------------------

def test_deliver_notification_creates_the_inbox_row():
    user = User.objects.create_user("p2-inbox")
    outcome = services.deliver_notification(
        user, "publish", title="Your timetable changed",
        body="moved: x -> y", url="/my/")
    assert outcome == "inapp"  # no SMTP configured -> email channel is out
    row = Notification.objects.get(user=user)
    assert row.title == "Your timetable changed" and row.url == "/my/"
    assert row.read_at is None


@override_settings(**SMTP)
def test_deliver_notification_sends_email_when_channel_on():
    user = User.objects.create_user("p2-mail", email="p2-mail@example.test")
    outbox = _outbox()
    outcome = services.deliver_notification(
        user, "publish", title="t", email=("subj", "body"))
    assert outcome == "inapp+email"
    assert len(outbox) == 1 and outbox[0].to == ["p2-mail@example.test"]


@override_settings(**SMTP)
def test_email_pref_off_silences_only_the_email_channel():
    user = User.objects.create_user("p2-nopref", email="p2-nopref@example.test")
    NotificationPreference.objects.create(user=user, event_type="publish",
                                          inapp=True, email=False)
    outbox = _outbox()
    outcome = services.deliver_notification(
        user, "publish", title="t", email=("subj", "body"))
    assert outcome == "inapp" and outbox == []


@override_settings(EMAIL_BACKEND="no.such.Backend", EMAIL_HOST="smtp.p2.test")
def test_email_failure_keeps_the_inbox_row_and_audits():
    user = User.objects.create_user("p2-fail", email="p2-fail@example.test")
    outcome = services.deliver_notification(
        user, "publish", title="t", email=("subj", "body"))
    assert outcome == "inapp", "the inbox row is the channel that cannot be down"
    assert Notification.objects.filter(user=user).exists()
    assert AuditLog.objects.filter(action="notify_failed").exists()


def test_fan_out_dedupes_recipients_by_pk():
    user = User.objects.create_user("p2-dup")
    counts = services.fan_out("publish", [user, user, user], title="t")
    assert counts == {"notified": 1, "skipped": 0}
    assert Notification.objects.filter(user=user).count() == 1


def test_users_for_teacher_matches_linked_name_then_username():
    linked = _teacher_user("Prof X", username="px")
    assert [u.pk for u in services.users_for_teacher("Prof X")] == [linked.pk]
    bare = User.objects.create_user("bare-name")
    assert [u.pk for u in services.users_for_teacher("bare-name")] == [bare.pk]
    assert services.users_for_teacher("nobody-at-all") == []
    assert services.users_for_teacher("") == []
    assert services.users_for_teacher(None) == []


# --- 2.3: publish diff ----------------------------------------------------------

def test_compute_publish_diff_reports_moved_added_dropped():
    _seed_term(teacher="Prof Diff")
    old = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                          department=DEPT, state="archived")
    new = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                          department=DEPT, state="draft")
    _place(old, PREFIX + "S1", day=0)                    # moved to Tuesday
    _place(old, PREFIX + "S2", day=3, start="13:00")     # dropped
    _place(new, PREFIX + "S1", day=1)                    # the move's new row
    diff = services.compute_publish_diff(old, new)
    assert set(diff) == {"Prof Diff"}
    lines = diff["Prof Diff"]
    assert any(line.startswith("moved:") and PREFIX + "S1" in line for line in lines)
    assert any(line.startswith("dropped:") and PREFIX + "S2" in line for line in lines)
    assert len(lines) == 2


def test_compute_publish_diff_skips_teacherless_sessions():
    _seed_term()  # no teacher on either session
    old = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                          department=DEPT, state="archived")
    new = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                          department=DEPT, state="draft")
    _place(old, PREFIX + "S1", day=0)
    _place(new, PREFIX + "S1", day=1)
    assert services.compute_publish_diff(old, new) == {}


@override_settings(**SMTP, SCHED_WEBHOOK_URL="", SCHED_WEBHOOK_SECRET="")
@pytest.mark.django_db(transaction=True)
def test_publish_notifies_affected_teachers_with_the_diff():
    _teacher_user("Prof Pub", email="prof@example.test")
    old = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                          department=DEPT, state="draft")
    _place(old, PREFIX + "S1", day=0)
    TimetableVersion.objects.filter(pk=old.pk).update(state="published")
    draft = _seed_term(teacher="Prof Pub")
    _place(draft, PREFIX + "S1", day=1)  # the move
    outbox = _outbox()
    published, *_ = services.publish_version(draft.pk, idempotency_key="p2-diff")
    assert published.state == "published"
    rows = Notification.objects.filter(event_type="publish")
    assert rows.count() == 1
    row = rows.get()
    assert "moved:" in row.body and "added:" not in row.body
    assert row.url == "/my/"
    assert len(outbox) == 1 and outbox[0].to == ["prof@example.test"]
    # the republish replay touches nothing a second time
    services.publish_version(draft.pk, idempotency_key="p2-diff")
    assert Notification.objects.filter(event_type="publish").count() == 1
    assert len(outbox) == 1


@override_settings(**SMTP)
@pytest.mark.django_db(transaction=True)
def test_first_publish_notifies_added_blocks_only():
    _teacher_user("Prof First", email="first@example.test")
    draft = _seed_term(teacher="Prof First")
    _place(draft, PREFIX + "S1", day=0)
    outbox = _outbox()
    services.publish_version(draft.pk)
    row = Notification.objects.get(event_type="publish")
    assert "added:" in row.body and "moved:" not in row.body
    assert len(outbox) == 1


@pytest.mark.django_db(transaction=True)
def test_publish_diff_is_fail_safe(monkeypatch):
    _teacher_user("Prof Boom", username="profboom")
    draft = _seed_term(teacher="Prof Boom")
    _place(draft, PREFIX + "S1", day=0)
    monkeypatch.setattr(services, "compute_publish_diff", lambda *a, **k: 1 / 0)
    published, *_ = services.publish_version(draft.pk)
    assert published.state == "published"
    assert AuditLog.objects.filter(action="notify_failed",
                                   entity="publish_diff").exists()


# --- 2.4: threads + decisions ----------------------------------------------------

@pytest.fixture
def thread_world():
    owner = _teacher_user("Prof Thread", email="thread@example.test",
                          department=DEPT, username="p2thread")
    hod = _teacher_user("Prof HOD", username="p2hod", role="hod", department=DEPT)
    change = services.create_change_request(
        teacher="Prof Thread", day=0, start="09:00", user=owner, can_write=False)
    # decisions run through role_of (groups/superuser), so the decider is a
    # superuser; the AppUser-level hod row above is the 2.5 routing record
    decider = User.objects.create_superuser("p2-decider")
    return owner, hod, change, decider


@override_settings(**SMTP)
def test_decide_records_trail_and_notifies_owner(thread_world):
    owner, _hod, change, decider = thread_world
    outbox = _outbox()
    services.decide_change_request(decider, change.pk, "approved")
    change.refresh_from_db()
    assert change.status == "approved"
    trail = list(change.comments.order_by("id"))
    assert len(trail) == 1 and trail[0].body == "Request approved."
    assert trail[0].author_name == "p2-decider"
    assert AuditLog.objects.filter(action="decision_comment",
                                   entity_id=str(change.pk)).exists()
    row = Notification.objects.get(user=owner, event_type="request_decided")
    assert "approved" in row.title
    assert len(outbox) == 1 and outbox[0].to == ["thread@example.test"]


@override_settings(**SMTP)
def test_decider_matching_the_owner_is_not_notified(thread_world):
    owner, _hod, change, _decider = thread_world
    outbox = _outbox()
    # the owner IS the decider (a teacher with the write role): deciding your
    # own request must not notify yourself
    User.objects.filter(pk=owner.pk).update(is_superuser=True, is_staff=True)
    services.decide_change_request(owner, change.pk, "rejected")
    assert not Notification.objects.filter(event_type="request_decided").exists()
    assert outbox == []


@override_settings(**SMTP)
def test_comment_notifies_the_other_side_without_notifying_the_author(thread_world):
    owner, hod, change, decider = thread_world
    outbox = _outbox()
    services.add_change_request_comment(decider, change, "Which room do you need?")
    assert Notification.objects.filter(user=owner, event_type="request_comment").count() == 1
    services.add_change_request_comment(owner, change, "Any theory room works.")
    assert Notification.objects.filter(user=owner, event_type="request_comment").count() == 1
    assert Notification.objects.filter(user=hod, event_type="request_comment").count() == 1
    assert Notification.objects.filter(user=decider, event_type="request_comment").count() == 1
    assert len(outbox) == 1
    assert change.comments.count() == 2


def test_thread_page_shows_trail_and_accepts_comments(thread_world):
    owner, _hod, change, decider = thread_world
    client = Client()
    client.force_login(owner)
    response = client.get(reverse("ui:request_thread", args=[change.pk]))
    assert response.status_code == 200
    assert "No comments yet" in response.content.decode()
    response = client.post(reverse("ui:request_thread", args=[change.pk]),
                           {"comment": "Please move me to Tuesday."})
    assert response.status_code == 302
    assert change.comments.filter(body__contains="Tuesday").exists()
    assert AuditLog.objects.filter(action="comment", entity_id=str(change.pk)).exists()
    # the decider's comment lands on the same trail
    client2 = Client()
    client2.force_login(decider)
    client2.post(reverse("ui:request_thread", args=[change.pk]), {"comment": "Checking."})
    assert change.comments.count() == 2


def test_thread_page_hides_invisible_requests(thread_world):
    _owner, _hod, change, _decider = thread_world
    stranger = _teacher_user("Prof Stranger", username="p2stranger")
    client = Client()
    client.force_login(stranger)
    # no such row AND somebody else's row: one outcome, 404
    assert client.get(reverse("ui:request_thread", args=[999999])).status_code == 404
    assert client.get(reverse("ui:request_thread", args=[change.pk])).status_code == 404


# --- 2.5: pending reminders -------------------------------------------------------

def _stale_request(days=10, teacher="Prof Thread"):
    from scheduler.models import ChangeRequest

    change = services.create_change_request(
        teacher=teacher, day=0, start="09:00", user=None, can_write=True)
    ChangeRequest.objects.filter(pk=change.pk).update(
        created_at=timezone.now() - timedelta(days=days))
    return change


def test_reminder_sweep_nags_admins_about_stale_pending(thread_world):
    _owner, _hod, _change, _decider = thread_world
    admin = User.objects.create_superuser("p2-admin")
    change = _stale_request()
    summary = services.pending_request_reminders()
    assert summary["nagged"] == [change.pk]
    row = Notification.objects.get(user=admin, event_type="pending_reminder")
    assert f"#{change.pk}" in row.title
    change.refresh_from_db()
    assert change.reminded_at is not None
    assert AuditLog.objects.filter(action="notify_reminder",
                                   entity_id=str(change.pk)).exists()


def test_reminder_cooldown_blocks_a_double_nag(thread_world):
    _owner, _hod, _change, _decider = thread_world
    User.objects.create_superuser("p2-admin2")
    _stale_request()
    services.pending_request_reminders()
    count_after_first = Notification.objects.filter(
        event_type="pending_reminder").count()
    assert count_after_first >= 1
    services.pending_request_reminders()  # inside the 24h cooldown
    assert Notification.objects.filter(event_type="pending_reminder").count() \
        == count_after_first


def test_reminder_skips_fresh_decided_and_undated(thread_world):
    from scheduler.models import ChangeRequest

    _owner, _hod, _change, _decider = thread_world
    User.objects.create_superuser("p2-admin3")
    _stale_request(days=1)
    decided = _stale_request(days=10)
    decided.status = "approved"
    decided.save(update_fields=["status"])
    undated = _stale_request(days=10)
    ChangeRequest.objects.filter(pk=undated.pk).update(created_at=None)
    assert services.pending_request_reminders()["nagged"] == []
    assert not Notification.objects.filter(event_type="pending_reminder").exists()


def test_reminders_command_dry_run_then_confirm(thread_world, capsys):
    _owner, _hod, _change, _decider = thread_world
    User.objects.create_superuser("p2-admin4")
    unlinked_hod = User.objects.create_user("p2-unlinked-hod")
    unlinked_hod.groups.add(Group.objects.get_or_create(name="hod")[0])
    _stale_request()
    call_command("request_reminders")
    assert "dry run" in capsys.readouterr().out
    assert not Notification.objects.filter(event_type="pending_reminder").exists()
    assert not AppUser.objects.filter(user=unlinked_hod).exists()
    call_command("request_reminders", "--confirm")
    assert Notification.objects.filter(event_type="pending_reminder").exists()


def test_hod_reminders_stay_in_their_department(thread_world):
    _owner, hod, _change, _decider = thread_world
    other_hod = _teacher_user("Prof MECH", username="p2mech", role="hod",
                              department="MECH")
    User.objects.create_superuser("p2-admin5")
    _stale_request()  # Prof Thread sits in DEPT; the owner fixture set that
    services.pending_request_reminders()
    assert Notification.objects.filter(user=hod).exists()
    assert not Notification.objects.filter(user=other_hod).exists()


# --- 2.6: weekly digest ------------------------------------------------------------

@override_settings(**SMTP)
def test_digest_emails_each_teacher_their_own_blocks():
    prof = _teacher_user("Prof Digest", email="digest@example.test")
    _teacher_user("Prof Ghost")  # has a user but no session → not in digest
    _seed_term()  # the room + sessions the placements point at
    published = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                                department=DEPT, state="draft")
    _place(published, PREFIX + "S1", day=0)
    _place(published, PREFIX + "S2", day=1)
    TimetableVersion.objects.filter(pk=published.pk).update(state="published")
    Session.objects.filter(code=PREFIX + "S1").update(teacher="Prof Digest")
    Session.objects.filter(code=PREFIX + "S2").update(teacher="Prof Ghost")
    outbox = _outbox()
    call_command("teacher_digest")
    assert len(outbox) == 1
    message = outbox[0]
    assert message.to == ["digest@example.test"]
    assert len(message.attachments) == 2  # CSV + ICS
    row = Notification.objects.get(user=prof, event_type="weekly_digest")
    assert "Weekly digest sent" in row.title
    assert AuditLog.objects.filter(action="notify_digest").exists()


@override_settings(**SMTP)
def test_digest_honors_matrix_and_master_switch():
    _teacher_user("Prof Optout", email="optout@example.test")
    _seed_term()
    published = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                                department=DEPT, state="draft")
    _place(published, PREFIX + "S1", day=0)
    TimetableVersion.objects.filter(pk=published.pk).update(state="published")
    Session.objects.filter(code=PREFIX + "S1").update(teacher="Prof Optout")
    outbox = _outbox()
    user = services.users_for_teacher("Prof Optout")[0]
    NotificationPreference.objects.create(user=user, event_type="weekly_digest",
                                          inapp=True, email=False)
    call_command("teacher_digest")
    assert outbox == []
    with override_settings(NOTIFY_ON_DIGEST=False):
        call_command("teacher_digest")
    assert outbox == []
    assert not Notification.objects.filter(event_type="weekly_digest").exists()


# --- 2.7: webhook endpoints, fan-out, backoff --------------------------------------

def _endpoint(url, secret="ep-secret", active=True):
    with override_settings(SCHED_CREDENTIAL_KEY=MASTER_KEY):
        endpoint = WebhookEndpoint.objects.create(label="erp", url=url, active=active)
        endpoint.set_secret(secret)
        endpoint.save()
    return endpoint


def test_endpoint_secret_is_encrypted_at_rest():
    endpoint = _endpoint("https://erp.example.test/hook")
    assert endpoint._secret_encrypted.startswith("v1:")
    assert "ep-secret" not in endpoint._secret_encrypted
    with override_settings(SCHED_CREDENTIAL_KEY=MASTER_KEY):
        assert endpoint.secret_value() == "ep-secret"


def test_webhook_endpoints_falls_back_to_settings_without_rows():
    with override_settings(SCHED_WEBHOOK_URL="https://cfg.test/hook",
                           SCHED_WEBHOOK_SECRET="cfg-secret"):
        assert services.webhook_endpoints() == [("https://cfg.test/hook", "cfg-secret")]
    assert services.webhook_endpoints() == []


def test_webhook_endpoints_skips_inactive_and_unreadable():
    _endpoint("https://active.test/hook", active=True)
    _endpoint("https://off.test/hook", active=False)
    broken = WebhookEndpoint.objects.create(label="broken",
                                            url="https://broken.test/hook")
    broken._secret_encrypted = "v1:garbage"  # not a real envelope
    broken.save()
    with override_settings(SCHED_CREDENTIAL_KEY=MASTER_KEY):
        pairs = services.webhook_endpoints()
    assert [url for url, _secret in pairs] == ["https://active.test/hook"]


@override_settings(SCHED_WEBHOOK_URL="", SCHED_WEBHOOK_SECRET="",
                   SCHED_CREDENTIAL_KEY=MASTER_KEY)
@pytest.mark.django_db(transaction=True)
def test_dispatch_fans_out_to_every_active_endpoint(monkeypatch):
    _endpoint("https://erp.example.test/hook", secret="secret-a")
    _endpoint("https://erp2.example.test/hook", secret="secret-b")
    seen = []

    def fake_post(body, url=None, secret=None):
        seen.append((url, secret))
        return True, 200, ""

    monkeypatch.setattr(webhooks, "post_event", fake_post)
    draft = _seed_term()
    _place(draft, PREFIX + "S1", day=0)
    services.publish_version(draft.pk)
    event = PublishEvent.objects.get(version=draft)
    deliveries = WebhookDelivery.objects.filter(event=event).order_by("url")
    assert deliveries.count() == 2
    assert {d.url for d in deliveries} == {"https://erp.example.test/hook",
                                           "https://erp2.example.test/hook"}
    assert len({d.delivery_id for d in deliveries}) == 2, \
        "each receiver owns its own dedup identity"
    assert set(seen) == {("https://erp.example.test/hook", "secret-a"),
                         ("https://erp2.example.test/hook", "secret-b")}


def test_delivery_is_unique_per_event_and_url():
    draft = _seed_term()
    event = PublishEvent.objects.create(version=draft, event_id=uuid.uuid4(),
                                        payload={})
    WebhookDelivery.objects.create(event=event, delivery_id=uuid.uuid4(),
                                   url="https://x.test/hook")
    WebhookDelivery.objects.create(event=event, delivery_id=uuid.uuid4(),
                                   url="https://y.test/hook")  # second endpoint: fine
    with pytest.raises(IntegrityError):
        WebhookDelivery.objects.create(event=event, delivery_id=uuid.uuid4(),
                                       url="https://x.test/hook")


@override_settings(SCHED_WEBHOOK_URL="https://cfg.test/hook",
                   SCHED_WEBHOOK_SECRET="cfg-secret")
def test_backoff_stamped_on_failure_and_cleared_on_success(monkeypatch):
    draft = _seed_term()
    event = PublishEvent.objects.create(version=draft, event_id=uuid.uuid4(),
                                        payload={"label": "x"})
    calls = {"n": 0}

    def flaky(body, url=None, secret=None):
        calls["n"] += 1
        return (False, None, "down") if calls["n"] % 2 == 1 else (True, 200, "")

    monkeypatch.setattr(webhooks, "post_event", flaky)
    delivery = services.dispatch_publish_event(event)[0]
    assert delivery.ok is False and delivery.next_attempt_at is not None
    first_backoff = delivery.next_attempt_at
    assert first_backoff > timezone.now()
    again = services.redeliver(delivery)
    assert again.ok is True and again.next_attempt_at is None
    assert again.attempts == 2
    # a later failure backs off LONGER than the first (2 → 4 minutes)
    WebhookDelivery.objects.filter(pk=again.pk).update(ok=False)
    again.refresh_from_db()
    services.redeliver(again)
    again.refresh_from_db()
    assert again.next_attempt_at is not None and again.next_attempt_at > first_backoff


@override_settings(SCHED_WEBHOOK_URL="https://cfg.test/hook",
                   SCHED_WEBHOOK_SECRET="cfg-secret")
@pytest.mark.django_db(transaction=True)
def test_retry_command_respects_backoff(monkeypatch, capsys):
    draft = _seed_term()
    _place(draft, PREFIX + "S1", day=0)
    monkeypatch.setattr(webhooks, "post_event",
                        lambda body, url=None, secret=None: (False, None, "down"))
    services.publish_version(draft.pk)
    delivery = WebhookDelivery.objects.get()
    assert delivery.next_attempt_at is not None
    # still inside its backoff window: nothing due, nothing fired
    call_command("webhook_retry")
    assert "no undelivered publish events" in capsys.readouterr().out
    delivery.refresh_from_db()
    assert delivery.attempts == 1 and delivery.ok is False
    # force it due: the dry run lists it and sends nothing; --confirm delivers
    WebhookDelivery.objects.update(next_attempt_at=None)
    call_command("webhook_retry")
    out = capsys.readouterr().out
    assert f"{PREFIX}SEM/{DEPT}" in out and "dry run" in out
    monkeypatch.setattr(webhooks, "post_event",
                        lambda body, url=None, secret=None: (True, 200, ""))
    call_command("webhook_retry", "--confirm")
    delivery.refresh_from_db()
    assert delivery.ok is True and delivery.status_code == 200


def test_webhook_admin_pages_render():
    endpoint = _endpoint("https://erp.example.test/hook")
    draft = _seed_term()
    event = PublishEvent.objects.create(version=draft, event_id=uuid.uuid4(),
                                        payload={"label": "x"})
    WebhookDelivery.objects.create(event=event, delivery_id=uuid.uuid4(),
                                   url=endpoint.url)
    admin = User.objects.create_superuser("p2-webmaster")
    client = Client()
    client.force_login(admin)
    assert client.get("/admin/scheduler/webhookendpoint/").status_code == 200
    assert client.get(
        f"/admin/scheduler/webhookendpoint/{endpoint.pk}/change/").status_code == 200
    assert client.get("/admin/scheduler/publishevent/").status_code == 200
    assert client.get(
        f"/admin/scheduler/publishevent/{event.pk}/change/").status_code == 200
    assert client.get("/admin/scheduler/webhookdelivery/").status_code == 200


# --- the HTTP faces: inbox + prefs matrix -------------------------------------------

def test_inbox_lists_own_rows_and_marks_read():
    user = User.objects.create_user("p2-self")
    other = User.objects.create_user("p2-other")
    Notification.objects.create(user=user, event_type="publish", title="mine", url="/my/")
    Notification.objects.create(user=other, event_type="publish", title="theirs")
    client = Client()
    client.force_login(user)
    response = client.get(reverse("ui:inbox"))
    assert response.status_code == 200
    body = response.content.decode()
    assert "mine" in body and "theirs" not in body
    assert response.context["unread_notifications"] == 1
    row = Notification.objects.get(user=user)
    client.post(reverse("ui:inbox"), {"action": "read", "id": row.pk})
    row.refresh_from_db()
    assert row.read_at is not None
    Notification.objects.create(user=user, event_type="repair", title="second")
    client.post(reverse("ui:inbox"), {"action": "read_all"})
    assert not Notification.objects.filter(user=user, read_at__isnull=True).exists()


def test_inbox_redirects_anonymous_to_login():
    response = Client().get(reverse("ui:inbox"))
    assert response.status_code == 302 and "/login" in response["Location"]


def test_notifications_page_renders_matrix_and_saves_it():
    user = User.objects.create_user("p2-matrix")
    client = Client()
    client.force_login(user)
    response = client.get(reverse("ui:notifications"))
    assert response.status_code == 200
    body = response.content.decode()
    assert 'name="inapp_publish"' in body and 'name="email_weekly_digest"' in body
    assert "NOTIFY_ON_DIGEST" in body
    # submitting the form with only two boxes checked opts out of the rest
    client.post(reverse("ui:notifications"), {
        "action": "prefs",
        "inapp_publish": "on", "email_publish": "on",
    })
    prefs = {p.event_type: p for p in NotificationPreference.objects.filter(user=user)}
    assert set(prefs) == {"publish", "request_decided", "request_comment",
                          "repair", "autopilot", "pending_reminder", "weekly_digest"}
    assert prefs["publish"].inapp and prefs["publish"].email
    assert not prefs["repair"].inapp and not prefs["repair"].email
    # a second save flips values in place — still one row per event type
    client.post(reverse("ui:notifications"), {"action": "prefs"})
    assert NotificationPreference.objects.filter(user=user).count() == 7
    prefs["publish"].refresh_from_db()
    assert not prefs["publish"].inapp


def test_repair_inbox_receipt_contract():
    """The repair view calls deliver_notification(email=None) — in-app only,
    master-switch aware. Pin the call the view makes."""
    user = User.objects.create_user("p2-repairer")
    outcome = services.deliver_notification(
        user, "repair", title="Repair draft created", url=reverse("ui:publish_page"))
    assert outcome == "inapp"
    assert Notification.objects.filter(user=user, event_type="repair").exists()
    with override_settings(NOTIFY_ON_REPAIR=False):
        outcome = services.deliver_notification(
            user, "repair", title="again", url=reverse("ui:publish_page"))
    assert outcome == "skipped:master-off"
