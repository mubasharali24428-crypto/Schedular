"""A5 P54 — weekly export email: published snapshot as CSV + ICS attachments.

Choice: `send_weekly(rows, label, recipients)` takes rows as a parameter (pure-style
like P39 `trend(events)`) because no export/ module imports scheduler/ (verified by
grep) — the operator reads the snapshot; this module only shapes + sends.

Operator one-liner (no cron/celery — the operator runs it):
python manage.py shell -c "from scheduler.views_ui import _saved_assignments; from export.weekly_email import send_weekly; label, rows = _saved_assignments(); print(send_weekly(rows or [], label or 'draft', ['hod@example.edu']))"
"""
from __future__ import annotations

from django.conf import settings
from django.core.mail import EmailMessage

from export.build import to_csv
from export.formats import build_ics


def _smtp_configured() -> bool:
    """P46 rule mirrored: blank or Django's "localhost" default = disabled."""
    return (getattr(settings, "EMAIL_HOST", "") or "") not in ("", "localhost")


def send_weekly(rows, label: str, recipients, provenance_line: str = "") -> dict:
    """Email the published snapshot; returns {sent, label, rows, to}.

    Disabled (no recipients, no SMTP env, or no rows) -> {sent: False}, no send.
    """
    to = [address.strip() for address in (recipients or []) if (address or "").strip()]
    count = len(rows or [])
    if not to or not _smtp_configured() or not count:
        return {"sent": False, "label": label, "rows": count, "to": to}
    try:
        message = EmailMessage(
            f"[Scheduler] Weekly timetable: {label}",
            # The label is supplied by the caller: P62 froze these modules to
            # carry no provenance literals, and the attachments are machine
            # bytes. Only the human-readable body line is decorated.
            f"Published timetable {label}: {count} blocks attached (CSV + ICS)."
            + (f"\n{provenance_line}" if provenance_line else ""),
            settings.DEFAULT_FROM_EMAIL,
            to,
        )
        message.attach(f"timetable-{label}.csv", to_csv(rows, version=label), "text/csv")
        message.attach(f"timetable-{label}.ics", build_ics(rows, version=label), "text/calendar")
        message.send()
    except Exception:
        # Fail-safe False (P53 posture, not P45 fail-loud): a scheduled job must
        # never crash the scheduler — the operator sees sent=False and retries.
        return {"sent": False, "label": label, "rows": count, "to": to}
    return {"sent": True, "label": label, "rows": count, "to": to}
