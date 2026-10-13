"""P67 (A1) — structured log field builders (pure, stdlib only at import).

Import note: `audit_context` is imported lazily from `scheduler.security`
(A0-owned, READ ONLY — never edited here). Import+reuse of the read-only
actor/ip source follows the P44 precedent; this module writes nothing to it.

P52 adds the three runtime pieces the builders were missing — a JSON
formatter, a request-id filter and the id generator — so `config/settings.py`
LOGGING and `SecurityMiddleware` can share one correlation seam. Stdlib only
(`logging`, `json`, `re`, `uuid`); importable without Django configured.
"""
from __future__ import annotations

import contextlib
import datetime
import json
import logging
import re
import uuid
from contextvars import ContextVar
from typing import Any, Iterator

_request_id: ContextVar[str] = ContextVar("scheduler_log_request_id", default="")

# Inbound correlation header. Echoed on the response so a user or browser
# devtools can quote the id back to the operator.
REQUEST_ID_HEADER = "X-Request-ID"
# An inbound id is attacker-controlled: only hex-ish, bounded, single-line
# values are echoed into logs. Everything else is replaced by a fresh id.
REQUEST_ID_MAX_LEN = 64
_SAFE_REQUEST_ID = re.compile(rf"\A[A-Za-z0-9._:-]{{1,{REQUEST_ID_MAX_LEN}}}\Z")


def request_id() -> str:
    """Current scope's hex request id ("" outside any scope)."""
    return _request_id.get()


def sanitize_request_id(raw: Any) -> str:
    """`raw` when it is safe to write into a log line, else "".

    Log-injection control: the charset rejects CR/LF, NUL, spaces, ANSI
    escapes and everything else non-printable, and the length bound caps the
    per-line cost. Never raises.
    """
    if not isinstance(raw, str):
        return ""
    if not _SAFE_REQUEST_ID.match(raw):
        return ""
    return raw


def new_request_id() -> str:
    """Fresh 32-char hex id (uuid4 is not a secret, only a correlation key)."""
    return uuid.uuid4().hex


def inbound_request_id(headers: Any) -> str:
    """Sanitized `X-Request-ID` off a request's headers ("" when absent/hostile).

    Accepts anything with a `.get` (Django `HttpHeaders`, a plain dict, WSGI
    environ); both header casings are tried so plain dicts work too.
    """
    getter = getattr(headers, "get", None)
    if getter is None:
        return ""
    return sanitize_request_id(getter(REQUEST_ID_HEADER) or getter(REQUEST_ID_HEADER.lower()) or "")


def resolve_request_id(raw: Any) -> str:
    """Honour a safe inbound id, else generate one (never propagates junk)."""
    return sanitize_request_id(raw) or new_request_id()


@contextlib.contextmanager
def request_scope(inbound: Any = None) -> Iterator[str]:
    """Scope a request id: the sanitized `inbound` value, or a generated one."""
    rid = resolve_request_id(inbound)
    token = _request_id.set(rid)
    try:
        yield rid
    finally:
        _request_id.reset(token)


@contextlib.contextmanager
def log_scope() -> Iterator[str]:
    """Set a fresh hex request id for the scope (tests/non-HTTP callers)."""
    with request_scope() as rid:
        yield rid


def event(
    action: str,
    entity: str,
    entity_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """One structured log payload: ts/request_id/actor/ip/action/entity(+extra)."""
    from scheduler.security import audit_context  # read-only reuse, see docstring

    actor, ip = audit_context()
    payload: dict[str, Any] = {
        "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "request_id": _request_id.get(),
        "actor": actor,
        "ip": ip,
        "action": action,
        "entity": entity,
        "entity_id": entity_id,
    }
    if extra:
        payload.update(dict(extra))
    return payload


def as_json(entry: dict[str, Any]) -> str:
    """One-line JSON: sorted keys, no spaces."""
    return json.dumps(entry, sort_keys=True, separators=(",", ":"))


# --- Runtime pieces (P52) ---------------------------------------------------

# Attributes the logging module puts on every record — anything else in
# `record.__dict__` arrived via `extra=` and is merged into the JSON object.
_RESERVED = frozenset(logging.LogRecord("", 0, "", 0, "", None, None).__dict__)


def _utc_iso(created: Any) -> str:
    """UTC ISO-8601 for a record timestamp; never raises."""
    try:
        return datetime.datetime.fromtimestamp(float(created), datetime.timezone.utc).isoformat()
    except Exception:  # noqa: BLE001 — a bad timestamp is not worth a failed line
        return datetime.datetime.now(datetime.timezone.utc).isoformat()


class JsonFormatter(logging.Formatter):
    """One JSON object per record — the log-aggregation contract.

    Core fields (timestamp/level/logger/message/request_id/module/function/
    lineno) are always present, `exc_info` when the record carries one, and
    any `extra=` fields alongside them, so an `event()` payload can be logged
    verbatim with `logger.info(..., extra=event(...))`.

    `format()` NEVER raises: a malformed record (bad format args, an
    unserialisable value) degrades to a minimal object rather than killing
    the logging pipeline for every later line.
    """

    def format(self, record: logging.LogRecord) -> str:
        try:
            # getattrs everywhere: a record with a stripped/unusual field must
            # still produce a usable line instead of dropping to the fallback.
            payload: dict[str, Any] = {
                "timestamp": _utc_iso(getattr(record, "created", 0)),
                "level": _safe_str(getattr(record, "levelname", "?")),
                "logger": _safe_str(getattr(record, "name", "?")),
                "message": _record_message(record),
                "request_id": _safe_str(getattr(record, "request_id", "") or ""),
                "module": _safe_str(getattr(record, "module", "")),
                # funcName is optional (and None on 3.13 unless passed) -> ""
                "function": _safe_str(getattr(record, "funcName", "") or ""),
                "lineno": getattr(record, "lineno", 0),
            }
            trace = _record_traceback(self, record)
            if trace:
                payload["exc_info"] = trace
            payload.update(_extra_fields(record))
            # ensure_ascii stays on: stdout may be ASCII under a POSIX locale,
            # and a surrogate/emoji must not break the console handler.
            return json.dumps(payload, sort_keys=True, default=str)
        except Exception:  # noqa: BLE001 — logging is never allowed to raise
            return _fallback_line(record)


class RequestIdFilter(logging.Filter):
    """Put the scope's request id on every record (attached to each handler)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", ""):
            record.request_id = _request_id.get()
        return True


def _record_message(record: logging.LogRecord) -> str:
    """Interpolated message, or the raw template when interpolation blows up."""
    try:
        return record.getMessage()
    except Exception:  # noqa: BLE001 — e.g. "%d" fed a string
        msg = getattr(record, "msg", "")
        return msg if isinstance(msg, str) else _describe(msg)


def _record_traceback(formatter: logging.Formatter, record: logging.LogRecord) -> str:
    """Rendered traceback, or "" when the record carries none."""
    try:
        if record.exc_info:
            return formatter.formatException(record.exc_info)
        return record.exc_text or ""
    except Exception:  # noqa: BLE001 — keep the line, flag the traceback
        return "unformattable exc_info"


def _extra_fields(record: logging.LogRecord) -> dict[str, Any]:
    """`extra=` fields only — never the logging module's own attributes."""
    return {
        key: value
        for key, value in record.__dict__.items()
        if key not in _RESERVED and key != "request_id" and not key.startswith("_")
    }


def _fallback_line(record: logging.LogRecord) -> str:
    """Last-resort single line: still valid JSON, still says where it came from."""
    payload = {
        "timestamp": _utc_iso(getattr(record, "created", 0)),
        "level": _safe_str(getattr(record, "levelname", "?")),
        "logger": _safe_str(getattr(record, "name", "?")),
        "message": "log record could not be formatted",
        "request_id": _safe_str(getattr(record, "request_id", "")),
        "module": _safe_str(getattr(record, "module", "")),
        "function": _safe_str(getattr(record, "funcName", "")),
        "lineno": getattr(record, "lineno", 0),
    }
    try:
        return json.dumps(payload, sort_keys=True, default=str)
    except Exception:  # noqa: BLE001 — even the fallback is best-effort
        return '{"error":"unformattable log record"}'


def _safe_str(value: Any) -> str:
    """`str()` that cannot raise; non-strings are repr'd (so "CRITICAL" stays bare)."""
    return value if isinstance(value, str) else _describe(value)


def _describe(value: Any) -> str:
    """`repr` that cannot raise (a broken __repr__ must not kill logging)."""
    try:
        return repr(value)
    except Exception:  # noqa: BLE001
        return f"<unrepresentable {type(value).__name__}>"
