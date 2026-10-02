"""P68 (A5) — error-reporting decision contract: LOG-BASED, wiring deferred.

Pins the decision (log-based via ADMINS + JSON stdout) so it can't silently
drift, plus the shapes the future wiring consumes. READ-ONLY imports only —
never touches scheduler/, solver/, templates/, ai/, export/, config/.
"""
import json
import os
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings  # noqa: E402

from scheduler import logfields  # noqa: E402  (read-only: shapes only, no wiring)

REPO = Path(__file__).resolve().parents[1]


def test_event_payload_shape():
    payload = logfields.event("publish", "TimetableVersion", entity_id="v1")
    assert {"ts", "request_id", "actor", "ip", "action", "entity", "entity_id"} <= set(payload)
    assert (payload["action"], payload["entity"], payload["entity_id"]) == (
        "publish", "TimetableVersion", "v1")


def test_as_json_one_line_sorted_roundtrip():
    with logfields.log_scope():
        payload = logfields.event("publish", "TimetableVersion")
        assert payload["request_id"] != ""
        line = logfields.as_json(payload)
    assert "\n" not in line
    assert json.loads(line) == payload
    assert line.index('"action"') < line.index('"entity"')  # sorted keys


def test_log_scope_resets_request_id():
    assert logfields.request_id() == ""
    with logfields.log_scope() as rid:
        assert logfields.request_id() == rid != ""
    assert logfields.request_id() == ""


def test_settings_admins_defined_shape():
    assert isinstance(settings.ADMINS, list)
    for item in settings.ADMINS:
        name, email = item  # ADMINS shape: [(name, email)]
        assert "@" in email and name


def test_decision_doc_states_log_based():
    doc = (REPO / "docs" / "error_reporting.md").read_text()
    assert "log-based" in doc
    assert "ADMINS" in doc and "as_json" in doc
