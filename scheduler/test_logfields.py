"""P67 (A1) — structured log fields: actor/ip carry, merge, JSON, scoping."""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from scheduler import logfields  # noqa: E402
from scheduler.security import _audit_ctx, audit_context  # noqa: E402


def test_event_carries_core_fields():
    with logfields.log_scope() as rid:
        entry = logfields.event("publish", "TimetableVersion", "3")
    assert (entry["action"], entry["entity"], entry["entity_id"]) == ("publish", "TimetableVersion", "3")
    assert entry["request_id"] == rid and rid
    assert (entry["actor"], entry["ip"]) == ("system", "")
    assert entry["ts"]


def test_extra_merge():
    entry = logfields.event("apply", "DisruptionEvent", extra={"total": 5})
    assert entry["total"] == 5 and entry["action"] == "apply"


def test_as_json_round_trip():
    import json

    entry = logfields.event("create", "Session", "S1", extra={"k": "v"})
    assert json.loads(logfields.as_json(entry)) == entry
    assert logfields.as_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'


def test_request_id_unique_per_scope():
    with logfields.log_scope() as first:
        with logfields.log_scope() as second:
            assert first and second and first != second
    assert logfields.request_id() == ""


def test_audit_context_default_outside_requests():
    assert audit_context() == ("system", "")


def test_event_reflects_request_actor_ip():
    token = _audit_ctx.set(("hod-anna", "10.0.0.9"))
    try:
        entry = logfields.event("decide", "ChangeRequest", "7")
    finally:
        _audit_ctx.reset(token)
    assert (entry["actor"], entry["ip"]) == ("hod-anna", "10.0.0.9")
