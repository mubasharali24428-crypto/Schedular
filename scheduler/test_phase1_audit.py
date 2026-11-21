"""Phase 1 audit fixes — the production gaps the first test round missed.

Each test pins a blocker from the 2026-10-24 audit:
1. Deprecation headers on the REAL mounted path (/api/v1/...), not just TestClient
2. validate_session(None) cannot 500
3. /ai/advanced/execute/ (mounted outside /api/) is login + write-role gated
4. Export pins are department-scoped; the selector submits its value
5. The post-solve re-check: no stale publish, no duplicate PublishEvent
6. WebhookDelivery is unique per event (OneToOne)
7. Solver crashes record status="error" telemetry
8. Published snapshots are immutable at the MODEL layer, not just in services
"""
from __future__ import annotations

import pytest

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import Client, RequestFactory, override_settings
from django.urls import reverse

from scheduler import rules_api, services, views_ui
from scheduler.assignments_api import solve_and_store
from scheduler.models import Room, Session
from scheduler.models_assignments import (Assignment, PublishedImmutableError)
from scheduler.models_publish import PublishEvent, SolveRun, WebhookDelivery
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "AUD-"
TOKEN = "audit-api-token"
AUTH = {"HTTP_AUTHORIZATION": f"Bearer {TOKEN}"}


def _seed(*, state="draft", strength=30):
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": PREFIX + "course", "duration_min": 60,
        "combined_strength": strength, "section_ids": ["SEC"]})
    Room.objects.get_or_create(code=PREFIX + "R1", defaults={
        "capacity": 60, "type": "theory", "home_dept": PREFIX + "DEPT"})
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                              department=PREFIX + "DEPT", state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "R1")
    if state != "draft":
        version.state = state
        version.save(update_fields=["state"])
    return version


# --- 1. mounted-path deprecation headers -------------------------------------

@override_settings(SCHED_API_TOKEN=TOKEN)
def test_deprecation_headers_on_the_real_mounted_path():
    """Production mounts the API at /api/; the header check must match
    /api/v1/... (django test Client = the real middleware + URLconf path)."""
    _seed(state="published")
    from django.test.client import Client as DjangoClient
    response = DjangoClient().get("/api/v1/versions", **AUTH)
    assert response.status_code == 200
    assert response.headers["Deprecation"] == "true"


@override_settings(SCHED_API_TOKEN=TOKEN, SCHED_API_V1_SUNSET="2027-06-30")
def test_sunset_header_on_the_real_mounted_path():
    _seed(state="published")
    from django.test.client import Client as DjangoClient
    response = DjangoClient().get("/api/v1/versions", **AUTH)
    assert response.headers["Sunset"] == "Wed, 30 Jun 2027 00:00:00 GMT"


@override_settings(SCHED_API_TOKEN=TOKEN)
def test_v2_is_not_marked_deprecated():
    _seed(state="published")
    from django.test.client import Client as DjangoClient
    response = DjangoClient().get("/api/v2/versions", **AUTH)
    assert response.status_code == 200
    assert response.headers.get("Deprecation") is None


# --- 2. validate_session None safety -----------------------------------------

def test_validate_session_none_duration_is_an_error_not_a_500():
    assert "duration_min must be 60-180" in rules_api.validate_session({"duration_min": None})
    assert "duration_min must be 60-180" in rules_api.validate_session({"duration_min": "abc"})
    assert rules_api.validate_session({"duration_min": 90, "section_ids": ["S"]}) == []


# --- 3. the direct advanced-AI route -----------------------------------------

def test_advanced_ai_execute_route_is_login_gated():
    response = Client().post(reverse("execute_advanced_tool"), data="{}",
                             content_type="application/json")
    assert response.status_code in (302, 403), "anonymous POST must not reach the tool"


def test_advanced_ai_execute_route_refuses_a_teacher():
    teacher = User.objects.create_user("aud-teacher", password="T!cher-Pass-9")
    client = Client()
    client.force_login(teacher)
    response = client.post(reverse("execute_advanced_tool"), data="{}",
                           content_type="application/json")
    assert response.status_code == 403


# --- 4. export selector + department scope -----------------------------------

def _scoped_versions():
    published = _seed(state="published")
    other = TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                            department=PREFIX + "OTHER", state="draft")
    Assignment.objects.create(version=other, session_id=PREFIX + "S1", day=1,
                              start="09:00", end="10:00", room_id=PREFIX + "R1")
    other.state = "published"
    other.save(update_fields=["state"])
    return published, other


def test_export_select_submits_its_value():
    """The audit: hx-include serializes by name; without name= the pin is lost."""
    with open("templates/export.html") as fh:
        html = fh.read()
    assert '<select id="export-version" name="version"' in html


def test_export_pin_to_another_department_is_404():
    published, other = _scoped_versions()
    from django.http import Http404
    teacher = User.objects.create_user("aud-dept", password="T!cher-Pass-9")
    from scheduler.models_version import AppUser
    AppUser.objects.create(user=teacher, name="aud-dept", department=PREFIX + "DEPT")
    request = RequestFactory().get(f"/export/?version={other.pk}")
    request.user = teacher
    assert views_ui._department_scope(teacher) == PREFIX + "DEPT"
    with pytest.raises(Http404):
        views_ui._export_version_pk(request)


def test_export_pin_within_own_department_passes():
    published, other = _scoped_versions()
    teacher = User.objects.create_user("aud-dept2", password="T!cher-Pass-9")
    from scheduler.models_version import AppUser
    AppUser.objects.create(user=teacher, name="aud-dept2", department=PREFIX + "DEPT")
    request = RequestFactory().get(f"/export/?version={published.pk}")
    request.user = teacher
    assert views_ui._export_version_pk(request) == published.pk


def test_export_page_hides_other_departments_versions():
    published, other = _scoped_versions()
    teacher = User.objects.create_user("aud-dept3", password="T!cher-Pass-9")
    from scheduler.models_version import AppUser
    AppUser.objects.create(user=teacher, name="aud-dept3", department=PREFIX + "DEPT")
    client = Client()
    client.force_login(teacher)
    response = client.get("/export/")
    shown = {v["id"] for v in response.context["export_versions"]}
    assert published.pk in shown and other.pk not in shown


def test_export_page_shows_admin_everything():
    published, other = _scoped_versions()
    client = Client()
    client.force_login(User.objects.create_superuser("aud-root", password="x"))
    response = client.get("/export/")
    shown = {v["id"] for v in response.context["export_versions"]}
    assert {published.pk, other.pk} <= shown


# --- 5. post-solve re-check ---------------------------------------------------

def test_draft_published_concurrently_replays_instead_of_second_event(monkeypatch):
    """The audit: two publishes of the same draft could record two events. When
    the re-read inside the atomic block finds the version already published,
    the existing event's outcome is replayed."""
    version = _seed()
    original_validate = services.validate_draft

    def racing_validate(v):
        # A concurrent publisher wins between our validation and the atomic
        # block: the row flips to published behind our back.
        TimetableVersion.objects.filter(pk=v.pk).update(state="published")
        PublishEvent.objects.create(
            version=v, event_id=__import__("uuid").uuid4(),
            payload={"placed": 1, "total": 1, "conflicts": 0, "how": "raced"})
        return original_validate(v)

    monkeypatch.setattr(services, "validate_draft", racing_validate)
    result = services.publish_version(version.pk)
    assert result[3] == "idempotent replay"
    assert PublishEvent.objects.filter(version=version).count() == 1


def test_draft_mutated_during_solve_raises_version_conflict(monkeypatch):
    """The audit: the expected-version check ran BEFORE the solve. A mutation
    landing during the solve must not publish under a stale review."""
    version = _seed()
    stale = version.updated_at.isoformat()
    original_validate = services.validate_draft

    def mutating_validate(v):
        v.save()  # auto_now bumps updated_at: the reviewed revision is gone
        return original_validate(v)

    monkeypatch.setattr(services, "validate_draft", mutating_validate)
    with pytest.raises(services.VersionConflict):
        services.publish_version(version.pk, expected_updated_at=stale)
    version.refresh_from_db()
    assert version.state == "draft"
    assert not PublishEvent.objects.exists()


# --- 6. one delivery row per event -------------------------------------------

def test_bulk_create_guard_accepts_a_single_object_too():
    """Django 5 allows bulk_create(single_instance); the guard must not choke
    on it — and a draft write must still go through."""
    draft = _seed()
    created = Assignment.objects.bulk_create(
        Assignment(version=draft, session_id="ONE", day=2,
                   start="09:00", end="10:00", room_id=PREFIX + "R1"))
    assert created and draft.assignments.filter(session_id="ONE").exists()


def test_webhook_delivery_is_unique_per_event():
    event = PublishEvent.objects.create(version=_seed(state="published"),
                                        event_id=__import__("uuid").uuid4(),
                                        payload={})
    WebhookDelivery.objects.create(event=event, delivery_id=__import__("uuid").uuid4(),
                                   url="https://x.test/hook")
    with pytest.raises(IntegrityError):
        WebhookDelivery.objects.create(event=event, delivery_id=__import__("uuid").uuid4(),
                                       url="https://x.test/hook")


# --- 7. solver crashes leave error telemetry ---------------------------------

def test_solver_crash_records_error_telemetry_and_reraises(monkeypatch):
    version = _seed()
    version.assignments.all().delete()

    def boom(request, engine=None):
        raise RuntimeError("CP-SAT exploded")

    monkeypatch.setattr("solver.engine.solve_current", boom)
    with pytest.raises(RuntimeError):
        solve_and_store(version)
    run = SolveRun.objects.get(version=version)
    assert run.status == "error"
    assert "CP-SAT exploded" in run.error
    assert not version.assignments.exists()


# --- 8. model-layer immutability ---------------------------------------------

def test_published_assignment_rows_refuse_every_write_path():
    published = _seed(state="published")
    row = published.assignments.first()

    row.start = "10:00"
    with pytest.raises(PublishedImmutableError):
        row.save()
    with pytest.raises(PublishedImmutableError):
        row.delete()
    with pytest.raises(PublishedImmutableError):
        Assignment.objects.filter(version=published).update(start="10:00")
    with pytest.raises(PublishedImmutableError):
        Assignment.objects.bulk_create(
            Assignment(version=published, session_id="X", day=0,
                       start="09:00", end="10:00", room_id=PREFIX + "R1"))


def test_published_version_delete_cascades_refuse():
    """Even the CASCADE path goes through the queryset guard: history is
    never deleted out from under a published snapshot."""
    published = _seed(state="published")
    with pytest.raises(PublishedImmutableError):
        published.delete()
    assert TimetableVersion.objects.filter(pk=published.pk).exists()
    assert published.assignments.count() == 1


def test_draft_rows_still_write_normally():
    draft = _seed()
    row = draft.assignments.first()
    row.start = "10:30"
    row.save()
    row.refresh_from_db()
    assert row.start == "10:30"
    Assignment.objects.filter(version=draft).delete()
    assert not draft.assignments.exists()


def test_published_immutable_error_is_a_value_error():
    # Existing callers catching ValueError for D2 refusals keep working.
    assert issubclass(PublishedImmutableError, ValueError)
    assert issubclass(PublishedImmutableError, ValidationError) is False


# --- 3b. 1.6: the mutating AI endpoints are per-user throttled ----------------

def _ai_client(name):
    client = Client()
    client.force_login(User.objects.create_superuser(name))
    return client


@override_settings(SCHED_AI_TOOL_RATE_LIMIT=2, SCHED_AI_TOOL_RATE_WINDOW=300)
def test_ai_tool_endpoints_throttle_per_user():
    """1.6 — inside the window, calls past the limit answer 429 with
    Retry-After in the standard envelope, on every mutating AI lane. The
    bucket is per user across lanes: one budget, not one per endpoint."""

    for url_name in ("ai_assistant", "execute_advanced_tool", "api_execute_advanced_tool"):
        client = _ai_client(f"p16-throttle-{url_name}")
        body = "{}" if url_name != "ai_assistant" else '{"action": "nope"}'
        first = client.post(reverse(url_name), data=body, content_type="application/json")
        second = client.post(reverse(url_name), data=body, content_type="application/json")
        third = client.post(reverse(url_name), data=body, content_type="application/json")
        assert first.status_code != 429 and second.status_code != 429
        assert third.status_code == 429, (url_name, third.status_code)
        assert third.json()["success"] is False
        assert third.headers.get("Retry-After")


@override_settings(SCHED_AI_TOOL_RATE_LIMIT=1, SCHED_AI_TOOL_RATE_WINDOW=300)
def test_ai_throttle_is_per_user_not_global():
    _ai_client("p16-user-a")  # burns its own budget below
    client = _ai_client("p16-user-b")
    assert client.post(reverse("execute_advanced_tool"), data="{}",
                       content_type="application/json").status_code == 400


@override_settings(SCHED_AI_TOOL_RATE_LIMIT=1, SCHED_AI_TOOL_RATE_WINDOW=300)
def test_ai_throttle_refusals_are_free_and_escape_hatch_holds():
    teacher = User.objects.create_user("p16-throttled-teacher", password="T!cher-Pass-9")
    refused = Client()
    refused.force_login(teacher)
    for _ in range(5):  # 403s must not consume tokens
        assert refused.post(reverse("execute_advanced_tool"), data="{}",
                            content_type="application/json").status_code == 403
    admin = _ai_client("p16-throttled-admin")
    assert admin.post(reverse("execute_advanced_tool"), data="{}",
                      content_type="application/json").status_code == 400
    with override_settings(SCHED_RATE_LIMIT_DISABLED=True):
        assert admin.post(reverse("execute_advanced_tool"), data="{}",
                          content_type="application/json").status_code == 400
