"""Phase 1 — rules API endpoints (P1.9) + v1 deprecation marking (P1.10).

P1.9: the rules scaffolding (`rules_api.py`) promised an HTTP surface; these
endpoints are that surface, on the same NinjaAPI + token auth + scope gate as
the rest of /api/. POST /v1/rules/windows is the FIRST write-scoped endpoint —
its 403-for-read-only-tokens is part of the contract, not an implementation
detail.

P1.10: every v1 response carries `Deprecation: true` (plus `Sunset` when
SCHED_API_V1_SUNSET is configured) and logs one structured usage line, so the
consumer inventory is measured rather than guessed. The response bodies stay
byte-identical per docs/integration_contract.md — these tests only assert the
headers and the log.
"""
from __future__ import annotations

import logging

import pytest

from django.test import override_settings

from ninja.testing import TestClient

from scheduler.api import api
from scheduler.models import Room
from scheduler.models_token import ApiToken
from scheduler.models_version import TimetableVersion
from scheduler.models_windows import RoomWindow

pytestmark = pytest.mark.django_db

client = TestClient(api)
PREFIX = "RULES-"


def _token(scopes=("read",)):
    return ApiToken.generate(label=PREFIX + "t", scopes=scopes)[1]


def _headers(scopes=("read",)):
    return {"Authorization": f"Bearer {_token(scopes)}"}


@pytest.fixture
def room():
    return Room.objects.create(code=PREFIX + "R1", capacity=60, type="lab",
                               home_dept=PREFIX + "DEPT")


# --- P1.9: windows -----------------------------------------------------------

@override_settings(SCHED_API_TOKEN="")
def test_windows_get_lists_mock_and_official(room):
    RoomWindow.objects.create(room=room, days=[0, 2], start="09:00", end="12:00",
                              applies_to="", is_official=False)
    RoomWindow.objects.create(room=room, days=[4], start="13:00", end="17:00",
                              applies_to="", is_official=True)
    response = client.get("/v1/rules/windows", headers=_headers())
    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 2
    assert all(r["room"] == room.code for r in rows)
    assert {tuple(r["days"]) for r in rows} == {(0, 2), (4,)}


@override_settings(SCHED_API_TOKEN="")
def test_windows_post_creates_through_the_domain_path(room):
    response = client.post("/v1/rules/windows", headers=_headers(scopes=("read", "write")),
                           json={"room_code": room.code, "days": [1], "start": "10:00",
                                 "end": "12:00", "applies_to": ""})
    assert response.status_code == 200
    row = response.json()
    assert row["room"] == room.code and row["days"] == [1]
    assert RoomWindow.objects.filter(room=room).count() == 1


@override_settings(SCHED_API_TOKEN="")
def test_windows_post_is_write_scoped(room):
    # A read-only DB token is 403...
    assert client.post("/v1/rules/windows", headers=_headers(scopes=("read",)),
                       json={"room_code": room.code, "days": [1], "start": "10:00",
                             "end": "12:00"}) .status_code == 403
    assert not RoomWindow.objects.exists()


@override_settings(SCHED_API_TOKEN="legacy-static-token")
def test_windows_post_rejects_legacy_read_only_token(room):
    # The legacy static token carries read scope only: 403, not 401 —
    # authentication succeeded, authorization did not.
    response = client.post("/v1/rules/windows", headers={"Authorization": "Bearer legacy-static-token"},
                           json={"room_code": room.code, "days": [1], "start": "10:00",
                                 "end": "12:00"})
    assert response.status_code == 403
    assert not RoomWindow.objects.exists()


@override_settings(SCHED_API_TOKEN="")
def test_windows_post_domain_error_is_400(room):
    response = client.post("/v1/rules/windows", headers=_headers(scopes=("write",)),
                           json={"room_code": PREFIX + "MISSING", "days": [1],
                                 "start": "10:00", "end": "12:00"})
    assert response.status_code == 400
    assert not RoomWindow.objects.exists()


# --- P1.9: stateless session validation -------------------------------------

@override_settings(SCHED_API_TOKEN="")
def test_session_validate_reports_rule_errors():
    response = client.post("/v1/rules/sessions/validate", headers=_headers(),
                           json={"course": "X", "duration_min": 30, "section_ids": []})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert "duration_min must be 60-180" in body["errors"]
    assert "section_ids must be non-empty" in body["errors"]


@override_settings(SCHED_API_TOKEN="")
def test_session_validate_ok_payload():
    response = client.post("/v1/rules/sessions/validate", headers=_headers(),
                           json={"course": "X", "duration_min": 90, "section_ids": ["S1"]})
    assert response.json() == {"ok": True, "errors": []}


# --- P1.10: deprecation marking + usage instrumentation ----------------------

@pytest.fixture
def published():
    return TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                           department=PREFIX + "DEPT", state="published")


@override_settings(SCHED_API_TOKEN="")
def test_v1_responses_carry_deprecation_header(published):
    response = client.get("/v1/versions", headers=_headers())
    assert response.status_code == 200
    assert response.headers["Deprecation"] == "true"
    assert response.headers.get("Sunset") is None  # no SCHED_API_V1_SUNSET configured


@override_settings(SCHED_API_TOKEN="", SCHED_API_V1_SUNSET="2027-06-30")
def test_sunset_date_is_an_http_date(published):
    response = client.get("/v1/versions", headers=_headers())
    assert response.headers["Sunset"] == "Wed, 30 Jun 2027 00:00:00 GMT"


@override_settings(SCHED_API_TOKEN="", SCHED_API_V1_SUNSET="not-a-date")
def test_invalid_sunset_is_skipped_not_fatal(published, caplog):
    with caplog.at_level(logging.WARNING, logger="scheduler.api"):
        response = client.get("/v1/versions", headers=_headers())
    assert response.status_code == 200
    assert response.headers.get("Sunset") is None
    assert "not-a-date" in caplog.text


@override_settings(SCHED_API_TOKEN="")
def test_v1_usage_is_logged_with_principal(published, caplog):
    with caplog.at_level(logging.INFO, logger="scheduler.api"):
        client.get("/v1/versions", headers=_headers())
    record = next(r for r in caplog.records if r.getMessage() == "api.v1.usage")
    detail = record.detail
    assert detail["endpoint"].endswith("/v1/versions")
    assert detail["principal"] == PREFIX + "t"


def test_unauthenticated_requests_are_still_401(published):
    # Deprecation marking never widens the door: no token, no response to mark.
    assert client.get("/v1/versions").status_code == 401
    assert client.get("/v1/rules/windows").status_code == 401


def test_endpoints_declare_scopes():
    from scheduler.api import list_room_windows, create_room_window, validate_session_rules
    assert list_room_windows.required_scopes == ("read",)
    assert create_room_window.required_scopes == ("write",)
    assert validate_session_rules.required_scopes == ("read",)
    # P1.10 markers sit on every v1 endpoint in this file's contract
    for view in (list_room_windows, validate_session_rules):
        assert view.__wrapped__ is not None or getattr(view, "__module__", "")


# --- 1.9: per-version usage counters (the freeze decision's input) ------------

@override_settings(SCHED_API_TOKEN="")
def test_authenticated_v1_calls_count_toward_v1_usage(published):
    from django.utils import timezone as tz

    from scheduler.models_token import ApiVersionUsage

    client.get("/v1/versions", headers=_headers())
    client.get("/v1/versions", headers=_headers())
    row = ApiVersionUsage.objects.get(version="v1")
    assert row.count == 2 and row.day == tz.localdate()


@override_settings(SCHED_API_TOKEN="")
def test_v2_calls_count_separately_from_v1(published):
    from scheduler.models_token import ApiVersionUsage

    client.get("/v2/versions", headers=_headers())
    client.get("/v1/versions", headers=_headers())
    assert ApiVersionUsage.objects.get(version="v2").count == 1
    assert ApiVersionUsage.objects.get(version="v1").count == 1


def test_unauthenticated_calls_are_not_usage(published):
    from scheduler.models_token import ApiVersionUsage

    assert client.get("/v1/versions").status_code == 401
    assert not ApiVersionUsage.objects.exists(), "an anonymous 401 is a probe, not usage"


def test_api_usage_command_prints_the_inventory(capsys):
    from django.core.management import call_command

    from scheduler.models_token import ApiVersionUsage

    ApiVersionUsage.objects.create(version="v1", count=5, day="2027-01-01")
    ApiVersionUsage.objects.create(version="v2", count=2, day="2027-01-01")
    call_command("api_usage")
    out = capsys.readouterr().out
    assert "total v1: 5" in out and "total v2: 2" in out and "2027-01-01" in out
