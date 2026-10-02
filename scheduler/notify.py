"""P45 — send-side email v1 (Django mail only; no UI, no preferences)."""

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
