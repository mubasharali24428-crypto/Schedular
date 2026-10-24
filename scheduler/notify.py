"""P45 — send-side email v1 (Django mail only; no UI, no preferences).

Phase 2 additions return (subject, body) TUPLES instead of sending: the
services-layer dispatcher (`deliver_notification`) owns the per-user gate
(matrix row + master switch) and the send, so an email built for one recipient
cannot leak to another. The original `notify_*` functions keep sending
directly — they serve the acting-user paths that predate the matrix.
"""

from django.conf import settings
from django.core.mail import send_mail

# P46 hooks (NOT wired here): publish_version, reschedule_apply, request_decide/create in views_ui.py.

_OFF = (
    "django.core.mail.backends.console.EmailBackend",
    "django.core.mail.backends.dummy.EmailBackend",
)


def enabled() -> bool:
    """True when a real backend is configured (settings read at call time)."""
    backend = getattr(settings, "EMAIL_BACKEND", "")
    return bool(backend) and backend not in _OFF


def send_email(subject: str, message: str, to: str) -> None:
    """The one send the dispatcher uses. Raises on failure — the caller owns
    the fail-safe (audit + continue)."""
    send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, [to])


def notify_publish(version_label: str, to: str) -> None:
    send_mail(
        f"[Scheduler] Timetable published: {version_label}",
        f"Version {version_label} is now published (ERP reads published only).",
        settings.DEFAULT_FROM_EMAIL,
        [to],
    )


def notify_request_waiting(request_id: int, teacher: str, to: str) -> None:
    send_mail(
        f"[Scheduler] Change request waiting: #{request_id}",
        f"Request #{request_id} from {teacher} is waiting for review.",
        settings.DEFAULT_FROM_EMAIL,
        [to],
    )


def notify_repair_applied(version_label: str, changed: int, total: int, to: str) -> None:
    send_mail(
        f"[Scheduler] Repair applied: {version_label}",
        f"Repair applied to {version_label}: {changed} of {total} blocks changed.",
        settings.DEFAULT_FROM_EMAIL,
        [to],
    )


# --- Phase 2: (subject, body) builders for the preference-gated dispatcher ---


def publish_diff_email(version_label: str, lines) -> tuple[str, str]:
    body = "\n".join(lines)
    return (f"[Scheduler] Your timetable changed: {version_label}",
            f"Version {version_label} was published and your blocks moved:\n\n{body}\n\n"
            f"Open My timetable to see your current schedule.")


def request_decided_email(request_id: int, teacher: str, status: str) -> tuple[str, str]:
    return (f"[Scheduler] Request #{request_id} {status}",
            f"Your change request #{request_id} ({teacher}) was {status}. "
            f"Open the request thread for the full trail.")


def request_comment_email(request_id: int, teacher: str, author: str) -> tuple[str, str]:
    return (f"[Scheduler] New comment on request #{request_id}",
            f"{author or 'Someone'} commented on request #{request_id} ({teacher}). "
            f"Open the thread to reply.")


def reminder_email(request_id: int, teacher: str, days: int) -> tuple[str, str]:
    return (f"[Scheduler] Request #{request_id} pending {days}+ days",
            f"Request #{request_id} from {teacher} has been pending for over {days} days. "
            f"Please decide it or comment why it is waiting.")


def weekly_digest_email(version_label: str, count: int) -> tuple[str, str]:
    return (f"[Scheduler] Your week ahead: {version_label}",
            f"Your published blocks for {version_label}: {count}. "
            f"CSV and ICS attached; the ICS subscribes in any calendar app.")
