"""Password reset: Django's token flow with an explicit delivery/throttle gate.

The reset link is single-use, expires per Django's token rules, and the form
answers the same way for known and unknown addresses (no account enumeration).
A deployment whose SMTP backend still points at the `localhost` default gets a
form error instead of a 500, and repeated requests from one address are capped.
"""
from __future__ import annotations

from django.conf import settings
from django.contrib.auth import views as auth_views
from django.core.cache import cache
from django.urls import reverse_lazy

from scheduler.security import client_ip

RESET_ATTEMPTS = 5
RESET_WINDOW_SECONDS = 3600


def email_delivery_ready() -> bool:
    """True unless the SMTP backend still points at Django's localhost default.

    Console/file/locmem backends deliver without an SMTP host, so they count as
    ready (that is how development and the test suite send mail).
    """
    backend = (getattr(settings, "EMAIL_BACKEND", "") or "").lower()
    if "smtp" not in backend:
        return True
    return (getattr(settings, "EMAIL_HOST", "") or "") not in ("", "localhost")


def _allow_reset_request(request) -> bool:
    key = f"password-reset:{client_ip(request)}"
    try:
        cache.add(key, 0, RESET_WINDOW_SECONDS)
        used = cache.incr(key)
    except Exception:  # noqa: BLE001 — a cache outage must not block recovery
        return True
    return used <= RESET_ATTEMPTS


class PasswordResetView(auth_views.PasswordResetView):
    template_name = "password_reset.html"
    email_template_name = "password_reset_email.txt"
    subject_template_name = "password_reset_subject.txt"
    success_url = reverse_lazy("password_reset_done")

    def form_valid(self, form):
        if not email_delivery_ready():
            form.add_error(
                None,
                "Email delivery is not configured on this server. "
                "Ask an administrator to reset your password.",
            )
            return self.form_invalid(form)
        if not _allow_reset_request(self.request):
            form.add_error(None, "Too many password reset requests. Try again later.")
            return self.form_invalid(form)
        return super().form_valid(form)
