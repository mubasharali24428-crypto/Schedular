"""P1.6 + 2.7 — retry webhook deliveries that did not succeed.

Two pass types:

1. ORPHAN EVENTS — a PublishEvent with no delivery rows at all (dispatch
   crashed before it could create them). `dispatch_publish_event` runs again,
   creating one delivery per configured endpoint.
2. FAILED DELIVERIES — rows with ok=False whose `next_attempt_at` (exponential
   backoff, stamped at every failure) is due. The retry reuses the SAME row
   and `delivery_id`, so a receiver deduplicates across attempts; a failed
   retry stamps a fresh, longer backoff.

Usage: `manage.py webhook_retry` (dry run by default; `--confirm` to send).
A daily cron is the intended cadence; the backoff keeps an outage from being
hammered by a shorter one.
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.utils import timezone

from scheduler import services
from scheduler.models_publish import PublishEvent, WebhookDelivery


class Command(BaseCommand):
    help = "Re-fire publish webhook deliveries that did not succeed (respecting backoff)"

    def add_arguments(self, parser):
        parser.add_argument("--confirm", action="store_true",
                            help="actually POST; without it, list what would fire")

    def handle(self, *args, **options):
        confirm = options["confirm"]
        now = timezone.now()

        orphans = list(PublishEvent.objects.filter(deliveries__isnull=True))
        for event in orphans:
            self.stdout.write(f"event {event.event_id} -> {event.payload.get('label', '')} "
                              f"(never dispatched)")
            if confirm:
                deliveries = services.dispatch_publish_event(event)
                if not deliveries:
                    self.stdout.write("  skipped: no webhook endpoint configured")
                else:
                    for delivery in deliveries:
                        self._report(delivery)

        due = list(
            WebhookDelivery.objects.filter(ok=False, next_attempt_at__isnull=True)
            | WebhookDelivery.objects.filter(ok=False, next_attempt_at__lte=now)
        )
        due.sort(key=lambda delivery: delivery.pk)
        if not due and not orphans:
            self.stdout.write("no undelivered publish events")
            return
        for delivery in due:
            event = delivery.event
            self.stdout.write(f"event {event.event_id} -> {event.payload.get('label', '')} "
                              f"({delivery.attempts} attempt(s), {delivery.url})")
            if confirm:
                self._report(services.redeliver(delivery))
        if not confirm and (due or orphans):
            self.stdout.write("dry run — nothing sent (use --confirm)")

    def _report(self, delivery: WebhookDelivery) -> None:
        if delivery.ok:
            self.stdout.write(f"  delivered (status {delivery.status_code})")
        else:
            when = (delivery.next_attempt_at.strftime("%Y-%m-%d %H:%M")
                    if delivery.next_attempt_at else "never")
            reason = delivery.last_error or delivery.status_code
            self.stdout.write(f"  failed again: {reason} (next attempt {when})")
