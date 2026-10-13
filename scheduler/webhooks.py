"""P53 — publish webhook, HMAC-signed (stdlib only; send-side, NOT wired)."""

import hashlib
import hmac
import json
import urllib.request
from datetime import datetime, timezone

from django.conf import settings

EVENT = "timetable.published"


def sign(payload_bytes: bytes, secret: str) -> str:
    """Header value for the raw body: 'sha256=<hex>'."""
    return "sha256=" + hmac.new(secret.encode(), payload_bytes, hashlib.sha256).hexdigest()


def fire_publish(version_label: str, placed: int, total: int, conflicts: int) -> bool:
    """POST the publish event; False when disabled/failing, never raises except blank secret."""
    url = getattr(settings, "SCHED_WEBHOOK_URL", "") or ""
    secret = getattr(settings, "SCHED_WEBHOOK_SECRET", "") or ""
    if not url:
        return False
    if not secret:
        raise ValueError("SCHED_WEBHOOK_SECRET blank: refusing unsigned publish webhook")
    body = json.dumps({"event": EVENT, "label": version_label, "placed": placed,
                       "total": total, "conflicts": conflicts,
                       "at": datetime.now(timezone.utc).isoformat()}).encode()
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Sched-Signature": sign(body, secret),
            "X-Sched-Event": EVENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            status = getattr(resp, "status", getattr(resp, "code", 0))
            return 200 <= status < 300
    except Exception:
        # Fail-safe: publish must never break on webhook outage — unlike P45 notify.py
        # which is fail-loud (zero try/except) so a missing mail server surfaces loudly.
        return False
