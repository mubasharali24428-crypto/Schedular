"""P49 (A1) — API v1 contract tests (ninja TestClient; published-only)."""
import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.test import override_settings  # noqa: E402

from ninja.testing import TestClient  # noqa: E402

from scheduler.api import api  # noqa: E402
from scheduler.models_assignments import Assignment  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402

TOKEN = "api-v1-test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
client = TestClient(api)


@pytest.fixture()
def seed():
    version = TimetableVersion.objects.create(semester="API-TERM", department="API", state="published")
    Assignment.objects.create(version=version, session_id="API-S1", day=0, start="09:00",
                              end="10:00", room_id="API-R1", substitute_teacher="t-sub")
    Assignment.objects.create(version=version, session_id="API-S2", day=1, start="09:00",
                              end="10:00", room_id="API-R1")
    TimetableVersion.objects.create(semester="API-DRAFT", department="API", state="draft")
    TimetableVersion.objects.create(semester="API-TERM", department="APIX", state="archived")
    yield version
    TimetableVersion.objects.filter(semester__in=("API-TERM", "API-DRAFT")).delete()


def test_no_token_is_401(seed):
    assert client.get("/v1/versions").status_code == 401
    assert client.get("/v1/versions/API-TERM/API/assignments").status_code == 401
    assert client.get("/v1/versions", headers=AUTH).status_code == 401  # fail-closed: no token configured


@override_settings(SCHED_API_TOKEN=TOKEN)
def test_versions_lists_published_only(seed):
    response = client.get("/v1/versions", headers=AUTH)
    assert response.status_code == 200
    rows = {(r["semester"], r["department"]): r for r in response.json()}
    assert rows[("API-TERM", "API")]["label"] == "API-TERM/API"
    assert ("API-DRAFT", "API") not in rows  # draft never listed
    assert ("API-TERM", "APIX") not in rows  # archived never listed
    assert client.get("/v1/versions", headers={"Authorization": "Bearer wrong"}).status_code == 401


@override_settings(SCHED_API_TOKEN=TOKEN)
def test_assignments_match_snapshot(seed):
    response = client.get("/v1/versions/API-TERM/API/assignments", headers=AUTH)
    assert response.status_code == 200
    rows = {r["session"]: r for r in response.json()}
    assert set(rows) == {"API-S1", "API-S2"} == {a.session_id for a in seed.assignments.all()}
    assert rows["API-S1"]["substitute_teacher"] == "t-sub"
    assert rows["API-S1"]["day"] == 0 and rows["API-S1"]["room"] == "API-R1"
    assert rows["API-S2"]["substitute_teacher"] is None


@override_settings(SCHED_API_TOKEN=TOKEN)
def test_unknown_version_is_404(seed):
    assert client.get("/v1/versions/API-NOPE/API/assignments", headers=AUTH).status_code == 404


@override_settings(SCHED_API_TOKEN=TOKEN)
def test_draft_only_term_is_404(seed):
    assert client.get("/v1/versions/API-DRAFT/API/assignments", headers=AUTH).status_code == 404
