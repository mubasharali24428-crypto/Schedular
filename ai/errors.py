"""One JSON error envelope for the AI/API views (R1.5, F-14).

Never echo exception text to a client: log it with the request id and return the id, so an
operator can find the traceback and a caller cannot read internals.
"""
from __future__ import annotations

import logging

from django.http import JsonResponse

from scheduler.logfields import request_id

log = logging.getLogger(__name__)


def server_error(message: str, status: int = 500) -> JsonResponse:
    """Call inside an `except` block: logs the active exception, returns the envelope."""
    log.exception(message)
    return JsonResponse(
        {"success": False, "error": message, "request_id": request_id()}, status=status)
