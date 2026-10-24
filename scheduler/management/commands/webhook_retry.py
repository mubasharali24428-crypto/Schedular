"""P1.6 — retry webhook deliveries that did not succeed.

Every PublishEvent with no successful WebhookDelivery is re-fired. The retry
reuses the SAME delivery row (and therefore the same `delivery_id`), so a
receiver that deduplicates on it never sees a second event identity — the
attempts counter just climbs.

Usage: `manage.py webhook_retry` (dry run by default; `--confirm` to send).
"""
from __future__ import annotations

from django.core.management.base import BaseCommand
from django.db.models import Count, Q

from scheduler import services
from scheduler.models_publish import PublishEvent


class Command(BaseCommand):
    help = "Re-fire publish events whose webhook delivery did not succeed"

    def add_arguments(self, parser):
        parser.add_argument("--confirm", action="store_true",
                            help="actually POST; without it, list what would fire")

    def handle(self, *args, **options):
        pending = (
            PublishEvent.objects
            .annotate(deliveries_ok=Count("delivery", filter=Q(delivery__ok=True)))
            .filter(deliveries_ok=0)
        )
        targets = list(pending)
        if not targets:
            self.stdout.write("no undelivered publish events")
            return
        for event in targets:
            try:
                attempts = event.delivery.attempts
            except PublishEvent.delivery.RelatedObjectDoesNotExist:
                attempts = 0  # dispatch crashed before creating the delivery row
            self.stdout.write(f"event {event.event_id} -> {event.payload.get('label', '')} "
                              f"({attempts} attempt(s))")
            if options["confirm"]:
                delivery = services.dispatch_publish_event(event)
                if delivery is None:
                    self.stdout.write("  skipped: no SCHED_WEBHOOK_URL configured")
                elif delivery.ok:
                    self.stdout.write(f"  delivered (status {delivery.status_code})")
                else:
                    self.stdout.write(f"  failed again: {delivery.last_error or delivery.status_code}")
