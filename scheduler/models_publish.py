"""Publish event outbox, webhook deliveries and solve telemetry (Phase 1).

Three tables that make publishing trustworthy rather than just possible:

- `PublishEvent` — one durable row per successful publish, written INSIDE the
  publish transaction. Before this table a publish was "state column flipped +
  an audit line"; a webhook could fire and the process could die before anything
  recorded that it fired, or the same publish could be applied twice by a
  retried request. Now the publish IS the event row: an `Idempotency-Key` that
  matches a stored event replays that event's recorded outcome instead of
  re-solving and re-publishing, and webhook delivery reads the outbox, never
  the request.

- `WebhookDelivery` — the delivery record of a PublishEvent against one
  subscriber, carrying a stable `delivery_id` (UUID) that is reused across
  retries so a receiver can deduplicate. Success/failure and the HTTP status
  are recorded; the retry command re-fires only deliveries without a success,
  respecting `next_attempt_at` (exponential backoff, 2.7). One row PER
  (EVENT, URL): an event fans out to every configured endpoint, each receiver
  getting its own `delivery_id`, and the unique constraint is what keeps a
  concurrent dispatch from minting a second row — and a second identity —
  for one (event, endpoint) pair.

- `SolveRun` — one row per `solve_and_store` call (P1.8 telemetry): the engine
  that ran, the shape and hash of its inputs, runtime, result counts and the
  ortools version when CP-SAT ran. Reproducibility data first; dashboards later.
"""
from django.db import models

from scheduler.models_version import TimetableVersion


class PublishEvent(models.Model):
    """Durable record of one successful publish (the outbox row)."""

    version = models.ForeignKey(
        TimetableVersion, on_delete=models.CASCADE, related_name="publish_events"
    )
    event_id = models.UUIDField(unique=True)
    #: Client-supplied Idempotency-Key. Unique + nullable: a publish without a
    #: key stays allowed (legacy callers), a keyed publish replays at most once.
    idempotency_key = models.CharField(max_length=255, null=True, blank=True, unique=True)
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=("version", "created_at"), name="pubevent_version_created_idx"),
        ]

    def __str__(self) -> str:
        return f"publish {self.event_id} -> {self.version}"


class WebhookDelivery(models.Model):
    """One delivery attempt (or retry chain) of a PublishEvent to one subscriber."""

    event = models.ForeignKey(
        PublishEvent, on_delete=models.CASCADE, related_name="deliveries"
    )
    #: Stable across retries of the same (event, endpoint): the receiver
    #: deduplicates on it.
    delivery_id = models.UUIDField(unique=True)
    url = models.CharField(max_length=500)
    ok = models.BooleanField(default=False)
    status_code = models.PositiveIntegerField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=1)
    last_error = models.CharField(max_length=500, blank=True, default="")
    #: Earliest time the retry command may fire this row again (2.7 backoff).
    #: NULL means "due now" — a first-failure row without a backoff stamp.
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("event", "url"),
                                    name="unique_delivery_per_event_url"),
        ]

    def __str__(self) -> str:
        return f"{self.delivery_id} -> {self.url} ({'ok' if self.ok else 'failed'})"


class SolveRun(models.Model):
    """Telemetry for one solve (P1.8): inputs, engine, outcome, reproducibility."""

    version = models.ForeignKey(
        TimetableVersion, on_delete=models.CASCADE, related_name="solve_runs"
    )
    department = models.CharField(max_length=32, null=True, blank=True)
    engine = models.CharField(max_length=16)
    status = models.CharField(max_length=16)  # "solved" | "infeasible" | "error"
    placed = models.PositiveIntegerField()
    conflicts = models.PositiveIntegerField()
    score = models.FloatField(null=True, blank=True)
    session_count = models.PositiveIntegerField()
    room_count = models.PositiveIntegerField()
    weights = models.JSONField(null=True, blank=True)
    input_hash = models.CharField(max_length=64)
    runtime_ms = models.PositiveIntegerField()
    #: ortools distribution version when engine == "cpsat", else "".
    solver_version = models.CharField(max_length=32, blank=True, default="")
    #: exception text when status == "error"; empty otherwise (audit fix: a
    #: crashed solve is telemetry too, not just a 500).
    error = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=("version", "created_at"), name="solverun_version_created_idx"),
        ]

    def __str__(self) -> str:
        return f"{self.engine}/{self.status} {self.placed}p {self.conflicts}c ({self.version})"
