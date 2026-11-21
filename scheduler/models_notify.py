"""Phase 2 (communication & trust) models: the in-app inbox, per-user
notification preferences, change-request threads and webhook endpoints.

Four tables, one rationale each:

- `Notification` (2.1) — one inbox row per (recipient, event). The inbox is the
  channel that survives a missing SMTP configuration: publish, repair and
  request events land here for everyone with an account, so "the right people
  were told" no longer depends on email being reachable.
- `NotificationPreference` (2.2) — one row per (user, event type) holding that
  user's channel × event matrix. A MISSING row means "all channels on": the
  matrix is opt-out, matching the pre-Phase-2 behaviour where every configured
  email went out. The NOTIFY_ON_* settings remain the global master switches
  ABOVE this matrix — a master switch kills the event for everyone; a matrix
  row only for one user.
- `ChangeRequestComment` (2.4) — the negotiation trail on a request. Decisions
  append a system comment, so approve/reject is a thread, not a silent flip.
- `WebhookEndpoint` (2.7) — the subscriber registry. Before this the only
  endpoint was SCHED_WEBHOOK_URL in settings; the outbox now fans out to every
  active row (settings stay the fallback when none exist), each endpoint
  owning its own HMAC secret, encrypted at rest like an LLMCredential key.

Every FK that would point at `models.py` uses a string reference: this module
is imported at the BOTTOM of models.py (the sibling-models pattern), so a real
import would be circular.
"""
from django.conf import settings
from django.db import models

#: The event types any channel can carry. The master switch each one reads is
#: mapped in services.NOTIFY_EVENT_MASTER; adding an event here without a
#: mapping there defaults its master switch to OFF.
NOTIFY_EVENTS = (
    ("publish", "Publish / my timetable changed"),
    ("request_decided", "My request was decided"),
    ("request_comment", "Request thread activity"),
    ("repair", "Repair draft created"),
    ("autopilot", "Weekly autopilot draft"),
    ("pending_reminder", "Pending request reminders"),
    ("weekly_digest", "Weekly digest email"),
)

NOTIFY_CHANNELS = (
    ("inapp", "In-app inbox"),
    ("email", "Email"),
    ("push", "Web push (installable app)"),
)


class Notification(models.Model):
    """One in-app inbox row (2.1). `url` is a site path the inbox links to."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    event_type = models.CharField(max_length=32)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True, default="")
    url = models.CharField(max_length=300, blank=True, default="")
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=("user", "read_at"), name="notif_user_read_idx"),
            models.Index(fields=("user", "-created_at"), name="notif_user_created_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.event_type} -> {self.user}: {self.title}"


class NotificationPreference(models.Model):
    """One cell of a user's channel × event matrix (2.2).

    Absence of a row means every channel on — prefs are opt-out. A row pins
    both channels for its event type; there is no row-per-channel because the
    matrix is edited and read as one row per event type.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notify_prefs"
    )
    event_type = models.CharField(max_length=32, choices=NOTIFY_EVENTS)
    inapp = models.BooleanField(default=True)
    email = models.BooleanField(default=True)
    push = models.BooleanField(default=True)  # C2: opt-out like the other channels

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("user", "event_type"),
                                    name="unique_pref_per_user_event"),
        ]

    def __str__(self) -> str:
        return f"{self.user}: {self.event_type} (inapp={self.inapp}, email={self.email}, push={self.push})"


class ChangeRequestComment(models.Model):
    """One entry on a request's negotiation trail (2.4).

    `author` is nullable because a decider account can be deleted; the trail
    must survive that, hence the denormalized `author_name`.
    """

    request = models.ForeignKey(
        "ChangeRequest", on_delete=models.CASCADE, related_name="comments"
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="+",
    )
    author_name = models.CharField(max_length=128, blank=True, default="")
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=("request", "created_at"), name="crc_request_created_idx"),
        ]

    def __str__(self) -> str:
        return f"#{self.request_id} {self.author_name}: {self.body[:40]}"


class WebhookEndpoint(models.Model):
    """One webhook subscriber (2.7): where publish events go and with what secret.

    The secret is encrypted with the same master-key envelope as LLM credentials
    (`scheduler.crypto`) — a webhook secret signs every payload, so storing it
    in the clear would put the receiver's trust anchor in a backup file.
    """

    label = models.CharField(max_length=100)
    url = models.CharField(max_length=500)
    _secret_encrypted = models.TextField(blank=True, default="", db_column="secret_encrypted")
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def set_secret(self, plaintext: str) -> None:
        """Encrypt `plaintext` into this row. Does not save — call `save()`.

        Raises when the master key is missing: a secret we cannot protect is
        not a secret we are willing to store in the clear (the LLMCredential
        rule, mirrored).
        """
        from scheduler import crypto

        self._secret_encrypted = crypto.encrypt(plaintext)

    def secret_value(self) -> str:
        """The plaintext secret, or "" when none was set. Fails closed:
        tampered rows raise rather than hand back garbage."""
        from scheduler import crypto

        if not self._secret_encrypted:
            return ""
        return crypto.decrypt(self._secret_encrypted)

    def __str__(self) -> str:
        return f"{self.label} -> {self.url}"


class PushSubscription(models.Model):
    """C2 — one browser push subscription (self-hosted VAPID web push).

    Delivered through pywebpush when the deployment installs it and configures
    the SCHED_VAPID_* keys; without either, delivery is skipped (never an
    error) and the inbox/email channels stand. Endpoints are unique: a
    re-subscribe of the same browser replaces its keys instead of stacking.
    """
    user = models.ForeignKey("auth.User", on_delete=models.CASCADE,
                             related_name="push_subscriptions")
    endpoint = models.URLField(max_length=500, unique=True)
    p256dh = models.CharField(max_length=128)
    auth = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-created_at",)

    def __str__(self) -> str:
        return f"push -> {getattr(self.user, 'username', '?')} ({self.endpoint[:40]}…)"
