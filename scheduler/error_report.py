"""Phase 5.3 — a logging.Handler that captures ERROR+ records as ErrorEvent rows.

Sentry-equivalent on the stack's own rules (no new libraries): the handler
attaches to the `django.request` and `scheduler` loggers via LOGGING, carries
the same `request_id` the access log and audit chain use (set on the record by
`logfields.RequestIdFilter`, which every configured handler already runs), and
never raises — an observability failure must not become a second outage.
Records are also rate-shaped: identical (logger, exc_type, message, path)
events inside `DEDUPE_SECONDS` collapse into the first row, so one pathological
endpoint cannot flood the table (Sentry's grouping, minimal).
"""
from __future__ import annotations

import hashlib
import logging
import time
from contextvars import ContextVar

from django.core.cache import cache

DEDUPE_SECONDS = 60
_capturing = ContextVar("capturing_error", default=False)


class ErrorReportHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if _capturing.get():
            return
        guard = _capturing.set(True)
        dedupe_key = None
        try:
            from django.db import transaction
            from scheduler.models_errors import ErrorEvent

            request_id = getattr(record, "request_id", "") or ""
            request = getattr(record, "request", None)
            path = str(getattr(record, "path", "") or getattr(request, "path", ""))[:200]
            status = getattr(record, "status_code", None) or getattr(record, "status", None)
            exc_type = ""
            if record.exc_info and record.exc_info[0] is not None:
                exc_type = record.exc_info[0].__name__[:128]
            message = str(record.getMessage())[:2000]
            fingerprint = f"{record.name}:{exc_type}:{message[:120]}:{path}"
            # Memcached rejects spaces/control characters; the digest also
            # bounds the key when exception text is long.
            digest = hashlib.sha1(fingerprint.encode("utf-8", "replace")).hexdigest()
            dedupe_key = f"errseen.{digest}"
            try:
                if not cache.add(dedupe_key, 1, DEDUPE_SECONDS):
                    return
            except Exception:  # noqa: BLE001 — cache outage must not stop capture
                pass
            # A failed insert (before migrations, or during an outage) must
            # not mark the caller's outer transaction as rollback-only.
            with transaction.atomic():
                ErrorEvent.objects.create(
                    logger_name=record.name[:128], level=record.levelname,
                    path=path, status=status if isinstance(status, int) else None,
                    request_id=request_id[:64], exc_type=exc_type, message=message)
        except Exception:  # noqa: BLE001 — never raise out of a logging handler
            if dedupe_key:
                try:
                    cache.delete(dedupe_key)
                except Exception:
                    pass
        finally:
            _capturing.reset(guard)


def recent_errors(limit: int = 100):
    """Newest captured errors for the viewer page."""
    from scheduler.models_errors import ErrorEvent

    return list(ErrorEvent.objects.all()[:limit])


def _now() -> float:  # test seam
    return time.time()
