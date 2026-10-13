"""P67 (A1) — structured log fields: actor/ip carry, merge, JSON, scoping.

P52 adds the runtime half that was dead until now: `JsonFormatter`,
`RequestIdFilter`, the inbound `X-Request-ID` log-injection control, and the
`SecurityMiddleware` access-log seam. No DB, no client — the middleware is
driven through `RequestFactory` so this file stays side-effect free.
"""
import json
import logging
import sys
from types import SimpleNamespace

import pytest

from django.http import HttpResponse
from django.test import RequestFactory, override_settings

from scheduler import logfields
from scheduler.security import (
    SecurityMiddleware,
    _audit_ctx,
    audit_context,
    client_ip,
)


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


# --- helpers ---------------------------------------------------------------


def _record(msg="hello", args=None, level=logging.INFO, name="scheduler.test",
            exc_info=None, func="test_fn", **extra):
    record = logging.LogRecord(name, level, __file__, 42, msg, args, exc_info, func)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


class _Explodes:
    """A value whose repr raises — must not take the logging pipeline down."""

    def __repr__(self):
        raise RuntimeError("no repr for you")


class _Collector(logging.Handler):
    """Captures raw records so a test can assert *count*, not just content."""

    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def access_log():
    logger = logging.getLogger("scheduler.access")
    collector = _Collector()
    propagate = logger.propagate
    logger.addHandler(collector)
    logger.propagate = False  # keep console/file noise out of the test output
    yield collector
    logger.removeHandler(collector)
    logger.propagate = propagate


def _request(method="get", path="/healthz/", **extra):
    request = getattr(RequestFactory(), method)(path, **extra)
    request.user = SimpleNamespace(is_authenticated=False)  # no DB, no auth
    return request


def _through_middleware(request, status=200, body="ok"):
    """Run SecurityMiddleware; also record what the view saw."""
    seen = {}

    def get_response(req):
        seen["request_id"] = logfields.request_id()
        seen["audit"] = audit_context()
        return HttpResponse(body, status=status)

    return SecurityMiddleware(get_response)(request), seen


# --- JsonFormatter ---------------------------------------------------------


def test_json_formatter_emits_one_json_object_for_a_normal_record():
    line = logfields.JsonFormatter().format(_record("hello world"))
    assert "\n" not in line
    payload = json.loads(line)
    assert payload["message"] == "hello world"
    assert (payload["level"], payload["logger"]) == ("INFO", "scheduler.test")
    assert (payload["module"], payload["lineno"]) == ("test_logfields", 42)
    assert payload["function"] == "test_fn"
    assert payload["timestamp"].endswith("+00:00")  # UTC, ISO 8601
    assert payload["request_id"] == ""
    assert "exc_info" not in payload


def test_json_formatter_carries_the_injected_request_id():
    with logfields.request_scope("abc123"):
        record = _record("scoped")
        assert logfields.RequestIdFilter().filter(record) is True
        assert record.request_id == "abc123"
        assert json.loads(logfields.JsonFormatter().format(record))["request_id"] == "abc123"


def test_json_formatter_includes_exc_info():
    try:
        raise ValueError("kaboom")
    except ValueError:
        exc_info = sys.exc_info()
    payload = json.loads(logfields.JsonFormatter().format(_record(exc_info=exc_info)))
    assert "Traceback" in payload["exc_info"] and "ValueError: kaboom" in payload["exc_info"]


def test_json_formatter_escapes_control_characters_so_a_line_stays_one_line():
    line = logfields.JsonFormatter().format(_record("evil\nline\r\n\x1b[31m\x00"))
    assert "\n" not in line and "\r" not in line and "\x1b" not in line and "\x00" not in line
    assert json.loads(line)["message"] == "evil\nline\r\n\x1b[31m\x00"


def test_json_formatter_merges_extra_fields_so_event_payloads_log_verbatim():
    record = _record("http.access")
    for key, value in logfields.event("access", "http", extra={"status": 200}).items():
        setattr(record, key, value)
    payload = json.loads(logfields.JsonFormatter().format(record))
    assert payload["status"] == 200 and payload["actor"] == "system"
    assert payload["action"] == "access" and payload["entity"] == "http"
    assert "lineno" in payload  # core fields survive the merge


def test_json_formatter_survives_a_malformed_record():
    # "%d" fed a string blows up inside record.getMessage().
    hostile = logging.LogRecord("scheduler.test", logging.ERROR, __file__, 1, "%d", ("nope",), None)
    line = logfields.JsonFormatter().format(hostile)
    assert json.loads(line)["level"] == "ERROR"


def test_json_formatter_survives_unserialisable_and_broken_values():
    for record in (
        _record("blob", blob=object()),
        _record("repr", level=logging.CRITICAL, blob=_Explodes()),
    ):
        line = logfields.JsonFormatter().format(record)
        assert json.loads(line)["level"] == record.levelname
    assert json.loads(logfields.JsonFormatter().format(_record("t")))["timestamp"]


def test_json_formatter_falls_back_when_the_timestamp_is_rubbish():
    line = logfields.JsonFormatter().format(_record("x", created="not-a-number"))
    assert json.loads(line)["timestamp"].endswith("+00:00")


def test_json_formatter_never_raises_on_a_record_with_fields_stripped():
    naked = logging.LogRecord("n", logging.INFO, __file__, 1, "m", None, None)
    for field in ("lineno", "module", "funcName", "created"):
        del naked.__dict__[field]
    payload = json.loads(logfields.JsonFormatter().format(naked))
    assert payload["message"] == "m" and payload["timestamp"].endswith("+00:00")


# --- RequestIdFilter -------------------------------------------------------


def test_request_id_filter_is_empty_outside_a_scope():
    record = _record("x")
    assert logfields.RequestIdFilter().filter(record) is True
    assert record.request_id == ""


def test_request_id_filter_keeps_an_explicitly_supplied_id():
    with logfields.request_scope("scope-id"):
        record = _record("x", request_id="explicit-id")
        logfields.RequestIdFilter().filter(record)
    assert record.request_id == "explicit-id"


# --- inbound X-Request-ID: the log-injection control ------------------------


@pytest.mark.parametrize("safe", ["abc123", "a" * logfields.REQUEST_ID_MAX_LEN, "0af7-b.c_d:e"])
def test_inbound_request_id_is_honoured_when_it_passes_the_check(safe):
    assert logfields.sanitize_request_id(safe) == safe
    assert logfields.resolve_request_id(safe) == safe
    assert logfields.inbound_request_id({logfields.REQUEST_ID_HEADER: safe}) == safe
    assert logfields.inbound_request_id({"x-request-id": safe}) == safe  # lowercase dict


HOSTILE_IDS = [
    "abc\ndef",                      # newline: forge a second log line
    "abc\r\ndef ghi",                # CRLF: same, plus a fake header
    "abc def",                       # space
    "a" * (logfields.REQUEST_ID_MAX_LEN + 1),  # over the length bound
    "\x00abc",                       # NUL
    "\x1b[31m",                      # ANSI escape
    "abc\x7f",                       # DEL / non-printable
    "<script>alert(1)</script>",     # markup
    "abc/def",                       # path-ish separator
    "naïve-id",                      # non-ASCII
    "",                              # empty
    "   ",                           # whitespace only
    None,                            # header present but empty
    12345,                           # wrong type
]


@pytest.mark.parametrize("hostile", HOSTILE_IDS)
def test_hostile_inbound_request_id_is_replaced_not_echoed(hostile):
    assert logfields.sanitize_request_id(hostile) == ""
    assert logfields.inbound_request_id({logfields.REQUEST_ID_HEADER: hostile}) == ""
    generated = logfields.resolve_request_id(hostile)
    assert generated != hostile
    assert len(generated) == 32 and all(c in "0123456789abcdef" for c in generated)


def test_inbound_request_id_on_headers_without_get():
    assert logfields.inbound_request_id(object()) == ""


# --- SecurityMiddleware: header + exactly one access log line ---------------


@override_settings(SCHED_REQUIRE_LOGIN=False)
def test_middleware_sets_the_response_header_and_logs_exactly_once(access_log):
    request = _request()
    response, seen = _through_middleware(request)

    rid = response[logfields.REQUEST_ID_HEADER]
    assert rid and rid != "-"
    assert len(rid) == 32
    assert seen["request_id"] == rid, "the view must run inside the request-id scope"
    assert len(access_log.records) == 1

    record = access_log.records[0]
    assert record.request_id == rid
    assert (record.method, record.path, record.status) == ("GET", "/healthz/", 200)
    assert record.actor == "anonymous"
    assert record.ip == client_ip(request)
    assert record.duration_ms >= 0.0
    assert logfields.request_id() == "", "the ContextVar must be reset on the way out"
    assert audit_context() == ("system", "")


@override_settings(SCHED_REQUIRE_LOGIN=False)
def test_middleware_access_line_renders_as_json_with_the_correlated_id(access_log):
    response, _ = _through_middleware(_request())
    payload = json.loads(logfields.JsonFormatter().format(access_log.records[0]))
    assert payload["request_id"] == response[logfields.REQUEST_ID_HEADER]
    assert payload["status"] == 200 and payload["path"] == "/healthz/"
    assert payload["logger"] == "scheduler.access"


@override_settings(SCHED_REQUIRE_LOGIN=False)
def test_middleware_honours_a_safe_inbound_request_id(access_log):
    request = _request(HTTP_X_REQUEST_ID="trace-9f2a")
    response, seen = _through_middleware(request)
    assert response[logfields.REQUEST_ID_HEADER] == "trace-9f2a"
    assert seen["request_id"] == "trace-9f2a"
    assert access_log.records[0].request_id == "trace-9f2a"


@override_settings(SCHED_REQUIRE_LOGIN=False)
@pytest.mark.parametrize("hostile", ["abc\r\nGET /admin/ HTTP/1.1", "a" * 300, "\x1b[2J"])
def test_middleware_never_echoes_a_hostile_inbound_request_id(hostile, access_log):
    response, seen = _through_middleware(_request(HTTP_X_REQUEST_ID=hostile))
    rid = response[logfields.REQUEST_ID_HEADER]
    assert rid != hostile and hostile not in rid
    assert len(rid) == 32
    assert seen["request_id"] == rid and access_log.records[0].request_id == rid


@override_settings(SCHED_REQUIRE_LOGIN=True)
def test_middleware_correlates_a_blocked_request_too(access_log):
    response, _ = _through_middleware(_request(path="/rooms/"))
    assert response.status_code == 302  # anonymous read -> login redirect
    assert len(access_log.records) == 1
    assert access_log.records[0].status == 302
    assert access_log.records[0].request_id == response[logfields.REQUEST_ID_HEADER]


@override_settings(SCHED_REQUIRE_LOGIN=False)
def test_middleware_resets_both_contexts_when_the_view_raises(access_log):
    def boom(request):
        raise RuntimeError("view exploded")

    request = _request()
    with pytest.raises(RuntimeError):
        SecurityMiddleware(boom)(request)
    assert logfields.request_id() == "" and audit_context() == ("system", "")
    assert access_log.records == []


@override_settings(SCHED_REQUIRE_LOGIN=False)
def test_middleware_never_logs_credentials_or_headers(access_log):
    request = _request(HTTP_COOKIE="sessionid=SUPERSECRET", HTTP_AUTHORIZATION="Bearer TOK123")
    request.POST = SimpleNamespace(get=lambda *a: "")  # guard reads username on login POSTs
    _through_middleware(request)
    line = logfields.as_json({k: str(v) for k, v in vars(access_log.records[0]).items()})
    assert "SUPERSECRET" not in line and "TOK123" not in line
    assert "Authorization" not in line and "Cookie" not in line
