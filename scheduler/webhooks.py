"""P53 — publish webhook, HMAC-signed (stdlib only).

Phase 1 (P1.6) wiring: `fire_publish` keeps its original signature and
fail-safe contract; `post_event` is the primitive the publish outbox
(`services.dispatch_publish_event`) uses, so a delivery that fails is recorded
against a stable `delivery_id` and can be retried by `manage.py webhook_retry`
without the receiver seeing a second event identity.
"""

import hashlib
import hmac
import json
import urllib.error
import urllib.request
from datetime import datetime, timezone

from django.conf import settings

EVENT = "timetable.published"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects instead of following them.

    The endpoint URL is validated (https, public host, port 443) when it is
    saved, but urllib follows 301/302/307 by default — so a permitted receiver
    could bounce the signed POST to `http://127.0.0.1:8000/admin/` after that
    check had already passed. Raising aborts the open(); `post_event` records it
    as a failed delivery like any other transport error.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            newurl, code, f"redirect to {newurl} refused by outbound policy", headers, fp
        )


# Passing an HTTPRedirectHandler subclass makes build_opener drop the default
# one, so a redirect response ends the delivery instead of being followed.
_OPENER = urllib.request.build_opener(_NoRedirect)


def sign(payload_bytes: bytes, secret: str) -> str:
    """Header value for the raw body: 'sha256=<hex>'."""
    return "sha256=" + hmac.new(secret.encode(), payload_bytes, hashlib.sha256).hexdigest()


def build_payload(*, label: str, placed: int, total: int, conflicts: int,
                  event_id=None, delivery_id=None, revision: str | None = None) -> bytes:
    """The signed body. `event_id`/`delivery_id` ride along once the outbox
    dispatches: the receiver deduplicates retries on `delivery_id`."""
    body = {"event": EVENT, "label": label, "placed": placed, "total": total,
            "conflicts": conflicts, "at": datetime.now(timezone.utc).isoformat()}
    if event_id is not None:
        body["event_id"] = str(event_id)
    if delivery_id is not None:
        body["delivery_id"] = str(delivery_id)
    if revision is not None:
        body["revision"] = revision
    return json.dumps(body).encode()


def post_event(payload_bytes: bytes, *, url: str | None = None,
               secret: str | None = None) -> tuple[bool, int | None, str]:
    """POST one signed body. Returns `(ok, status_code, error)` — never raises
    except a blank secret (config error, must be loud).

    `url`/`secret` default to the settings-configured endpoint; the 2.7
    endpoint registry passes each WebhookEndpoint's own pair so several
    subscribers can coexist with independent secrets.
    """
    url = (url if url is not None else getattr(settings, "SCHED_WEBHOOK_URL", "")) or ""
    secret = (secret if secret is not None else getattr(settings, "SCHED_WEBHOOK_SECRET", "")) or ""
    if not url:
        return False, None, ""
    if not secret:
        raise ValueError("SCHED_WEBHOOK_SECRET blank: refusing unsigned publish webhook")
    req = urllib.request.Request(
        url,
        data=payload_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Sched-Signature": sign(payload_bytes, secret),
            "X-Sched-Event": EVENT,
        },
        method="POST",
    )
    try:
        with _OPENER.open(req, timeout=5) as resp:
            status = getattr(resp, "status", getattr(resp, "code", 0))
            return 200 <= status < 300, status, ""
    except Exception as exc:  # noqa: BLE001 — fail-safe: publish must never break on webhook outage
        return False, None, str(exc)[:500]


def fire_publish(version_label: str, placed: int, total: int, conflicts: int,
                 event_id=None, delivery_id=None, revision: str | None = None) -> bool:
    """POST the publish event; False when disabled/failing, never raises except blank secret."""
    ok, _, _ = post_event(build_payload(
        label=version_label, placed=placed, total=total, conflicts=conflicts,
        event_id=event_id, delivery_id=delivery_id, revision=revision))
    return ok
