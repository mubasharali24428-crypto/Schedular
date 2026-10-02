"""P67 (A1) — structured log field builders (pure, stdlib only at import).

Import note: `audit_context` is imported lazily from `scheduler.security`
(A0-owned, READ ONLY — never edited here). Import+reuse of the read-only
actor/ip source follows the P44 precedent; this module writes nothing to it.
"""
from __future__ import annotations

import contextlib
import datetime
import json
import secrets
from contextvars import ContextVar
from typing import Any, Iterator

_request_id: ContextVar[str] = ContextVar("scheduler_log_request_id", default="")


def request_id() -> str:
    """Current scope's hex request id ("" outside any `log_scope`)."""
    return _request_id.get()


@contextlib.contextmanager
def log_scope() -> Iterator[str]:
    """Set a fresh hex request id for the scope (tests/middleware-future)."""
    token = _request_id.set(secrets.token_hex(8))
    try:
        yield _request_id.get()
    finally:
        _request_id.reset(token)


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
