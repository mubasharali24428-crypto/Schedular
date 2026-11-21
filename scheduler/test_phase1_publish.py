"""Phase 1 — publish transaction boundary, validation gate, webhook outbox, telemetry.

Service-level tests (mirrors test_services.py's approach: no HTTP where the
service is the contract). What each block pins:

* P1.1  — idempotency-key replay, expected-version conflict, PublishEvent rows
* P1.3  — validate_draft hard/warning split and the pre-publish hard gate
* P1.2  — store_assignments refuses a published snapshot (defence in depth
          behind solve_and_store's D2 gate)
* P1.6  — webhook dispatch after commit, WebhookDelivery recording, retry
          reuses the same delivery identity, retry command dry-run/-confirm
* P1.8  — SolveRun telemetry written by solve_and_store (stubbed solver)
"""
from __future__ import annotations

import json

import pytest

from django.test import override_settings

from scheduler import services, webhooks
from scheduler.assignments_api import solve_and_store, store_assignments
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_publish import PublishEvent, SolveRun, WebhookDelivery
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "P1-"
WEBHOOK_URL = "https://erp.example.test/hook"
WEBHOOK_SECRET = "s3cret"


def _seed(*, sessions=((PREFIX + "S1", 60),), rooms=((PREFIX + "R1", 60),), strength=30):
    for code, _duration in sessions:
        Session.objects.create(code=code, course=code + " course", duration_min=60,
                               combined_strength=strength, section_ids=["SEC1"])
    for code, capacity in rooms:
        Room.objects.create(code=code, capacity=capacity, type="theory",
                            home_dept=PREFIX + "DEPT")
    return TimetableVersion.objects.create(semester=PREFIX + "SEM",
                                           department=PREFIX + "DEPT", state="draft")


def _place(version, session_code, room_code, day=0, start="09:00", end="10:00"):
    return Assignment.objects.create(version=version, session_id=session_code, day=day,
                                     start=start, end=end, room_id=room_code)


# --- P1.1: idempotency -------------------------------------------------------

def test_publish_without_key_still_works_and_records_event():
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    published, placed, conflicts, how = services.publish_version(version.pk)
    assert published.state == "published" and placed == 1 and conflicts == 0
    assert how == "stored repaired snapshot kept"
    event = PublishEvent.objects.get(version=published)
    assert event.idempotency_key is None
    assert event.payload["label"] == f"{PREFIX}SEM/{PREFIX}DEPT"
    assert event.payload["placed"] == 1 and event.payload["revision"]


def test_idempotency_key_replays_the_recorded_outcome():
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    key = "publish-request-abc"
    first = services.publish_version(version.pk, idempotency_key=key)
    # A retry arrives after the publish committed (double-click, slow network).
    # It must touch nothing: same outcome, no second event, no archive cascade.
    replay = services.publish_version(version.pk, idempotency_key=key)
    assert replay[3] == "idempotent replay"
    assert (replay[1], replay[2]) == (first[1], first[2])
    assert PublishEvent.objects.filter(idempotency_key=key).count() == 1


def test_idempotency_replay_never_mutates_state():
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    services.publish_version(version.pk, idempotency_key="k1")
    services.archive_version(version.pk)
    replay = services.publish_version(version.pk, idempotency_key="k1")
    assert replay[3] == "idempotent replay"
    version.refresh_from_db()
    assert version.state == "archived", "replay reports the recorded outcome, it does not re-publish"


def test_non_draft_refuses_with_domain_error():
    published = _seed()
    published.state = "published"
    published.save(update_fields=["state"])
    with pytest.raises(services.DomainError):
        services.publish_version(published.pk)


# --- P1.1: expected-version gate --------------------------------------------

def test_expected_version_mismatch_raises_version_conflict():
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    stale = "2000-01-01T00:00:00+00:00"
    with pytest.raises(services.VersionConflict):
        services.publish_version(version.pk, expected_updated_at=stale)
    version.refresh_from_db()
    assert version.state == "draft", "a stale page must not publish"
    assert AuditLog.objects.filter(action="publish_conflict").exists()


def test_expected_version_match_publishes():
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    published, *_ = services.publish_version(
        version.pk, expected_updated_at=version.updated_at.isoformat())
    assert published.state == "published"


def test_expected_version_absent_publishes_legacy_clients():
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    published, *_ = services.publish_version(version.pk, expected_updated_at=None)
    assert published.state == "published"


# --- P1.3: validation gate ---------------------------------------------------

def test_validate_draft_clean_snapshot_has_no_findings():
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    report = services.validate_draft(version)
    assert report == {"hard": [], "warnings": []}


def test_validate_draft_reports_missing_unknown_and_overlap_as_hard():
    version = _seed(sessions=((PREFIX + "S1", 60), (PREFIX + "S2", 60)),
                    rooms=((PREFIX + "R1", 60), (PREFIX + "R2", 60)))
    _place(version, PREFIX + "S1", PREFIX + "R1")
    _place(version, PREFIX + "S2", PREFIX + "R1")  # same room, same slot
    _place(version, PREFIX + "S2", PREFIX + "NOPE")  # unknown room
    report = services.validate_draft(version)
    assert not any("not placed" in v for v in report["hard"])  # S2 IS placed
    assert any("unknown room" in v for v in report["hard"])
    assert any(f"room {PREFIX}R1" in v and "double-booked" in v for v in report["hard"])


def test_validate_draft_missing_session_is_a_visible_warning():
    """Not hard: drafts may cover a subset (department-scoped solves, a repair
    that could not place a session). The Validate Draft page shows it either way."""
    version = _seed(sessions=((PREFIX + "S1", 60), (PREFIX + "S2", 60)))
    _place(version, PREFIX + "S1", PREFIX + "R1")
    report = services.validate_draft(version)
    assert report["hard"] == []
    assert any("not placed in the draft" in w and PREFIX + "S2" in w for w in report["warnings"])


def test_validate_draft_unknown_session_reference_is_hard():
    version = _seed()
    _place(version, PREFIX + "GHOST", PREFIX + "R1")
    report = services.validate_draft(version)
    assert any("unknown session" in v for v in report["hard"])


def test_validate_draft_capacity_overrun_is_warning_not_hard():
    version = _seed(strength=50)
    _place(version, PREFIX + "S1", PREFIX + "R1")  # strength 50 into capacity 60: fine
    Room.objects.filter(code=PREFIX + "R1").update(capacity=40)
    report = services.validate_draft(version)
    assert report["hard"] == []
    assert any("capacity" in w for w in report["warnings"])


def test_hard_violation_blocks_publish_and_keeps_draft():
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "GHOST-ROOM")
    with pytest.raises(services.DomainError) as excinfo:
        services.publish_version(version.pk)
    assert "pre-publish validation" in str(excinfo.value)
    version.refresh_from_db()
    assert version.state == "draft"
    assert not PublishEvent.objects.exists(), "no event for a publish that never happened"


def test_same_session_overlapping_parts_are_hard():
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1", start="09:00", end="10:00")
    _place(version, PREFIX + "S1", PREFIX + "R1", start="09:30", end="10:30")
    report = services.validate_draft(version)
    assert any(f"session {PREFIX}S1" in v and "double-booked" in v for v in report["hard"])


# --- P1.2: published snapshots are immutable --------------------------------

def test_store_assignments_refuses_published_snapshot():
    published = _seed()
    published.state = "published"
    published.save(update_fields=["state"])
    with pytest.raises(ValueError, match="published snapshots are immutable"):
        store_assignments(published, [{"session_id": PREFIX + "S1", "day": 0, "start": "09:00",
                                       "end": "10:00", "room_id": PREFIX + "R1"}])


def test_store_assignments_allows_draft():
    draft = _seed()
    stored = store_assignments(draft, [{"session_id": PREFIX + "S1", "day": 0, "start": "09:00",
                                        "end": "10:00", "room_id": PREFIX + "R1"}])
    assert stored == 1 and draft.assignments.count() == 1


# --- P1.6: webhook outbox ----------------------------------------------------

@override_settings(SCHED_WEBHOOK_URL=WEBHOOK_URL, SCHED_WEBHOOK_SECRET=WEBHOOK_SECRET)
@pytest.mark.django_db(transaction=True)
def test_publish_dispatches_webhook_after_commit_and_records_delivery(monkeypatch):
    seen = {}
    def fake_post(body, url=None, secret=None):
        seen["body"], seen["url"], seen["secret"] = body, url, secret
        return True, 200, ""
    monkeypatch.setattr(webhooks, "post_event", fake_post)
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    published, *_ = services.publish_version(version.pk, idempotency_key="wh-1")
    event = PublishEvent.objects.get(version=published)
    delivery = WebhookDelivery.objects.get(event=event)
    assert seen["url"] == WEBHOOK_URL and seen["secret"] == WEBHOOK_SECRET
    payload = json.loads(seen["body"])
    assert payload["event"] == "timetable.published"
    assert payload["event_id"] == str(event.event_id)
    assert payload["delivery_id"] == str(delivery.delivery_id)
    assert payload["revision"] == event.payload["revision"]
    assert delivery.ok is True and delivery.status_code == 200
    assert delivery.delivered_at is not None


@override_settings(SCHED_WEBHOOK_URL=WEBHOOK_URL, SCHED_WEBHOOK_SECRET=WEBHOOK_SECRET)
@pytest.mark.django_db(transaction=True)
def test_webhook_outage_never_breaks_a_committed_publish(monkeypatch):
    def fail(body, url=None, secret=None):
        raise OSError("connection refused")
    monkeypatch.setattr(webhooks, "post_event", fail)
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    published, *_ = services.publish_version(version.pk)
    assert published.state == "published"
    delivery = WebhookDelivery.objects.get(event__version=published)
    assert delivery.ok is False and "connection refused" in delivery.last_error
    assert delivery.delivered_at is None


@override_settings(SCHED_WEBHOOK_URL=WEBHOOK_URL, SCHED_WEBHOOK_SECRET=WEBHOOK_SECRET)
@pytest.mark.django_db(transaction=True)
def test_retry_reuses_the_same_delivery_id(monkeypatch):
    seen_ids = []
    def fake_post(body, url=None, secret=None):
        seen_ids.append(json.loads(body)["delivery_id"])
        return len(seen_ids) == 2, (200 if len(seen_ids) == 2 else None), ""
    monkeypatch.setattr(webhooks, "post_event", fake_post)
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    published, *_ = services.publish_version(version.pk)
    event = PublishEvent.objects.get(version=published)
    first = WebhookDelivery.objects.get(event=event)
    first.ok, first.status_code, first.last_error = False, None, "down"
    first.next_attempt_at = None  # due now
    first.save()
    delivery = services.redeliver(first)  # what `webhook_retry --confirm` calls
    assert seen_ids[0] == seen_ids[1], "retry keeps one event identity for the receiver"
    assert delivery.ok is True and delivery.attempts == 2
    assert WebhookDelivery.objects.filter(event=event).count() == 1


@override_settings(SCHED_WEBHOOK_URL="", SCHED_WEBHOOK_SECRET=WEBHOOK_SECRET)
def test_no_webhook_url_means_no_delivery_row():
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    published, *_ = services.publish_version(version.pk)
    assert PublishEvent.objects.filter(version=published).exists()
    assert not WebhookDelivery.objects.exists()


@override_settings(SCHED_WEBHOOK_URL=WEBHOOK_URL, SCHED_WEBHOOK_SECRET=WEBHOOK_SECRET)
@pytest.mark.django_db(transaction=True)
def test_webhook_retry_command_reports_and_fixes(monkeypatch, capsys):
    from django.core.management import call_command
    monkeypatch.setattr(webhooks, "post_event",
                        lambda body, url=None, secret=None: (True, 200, ""))
    version = _seed()
    _place(version, PREFIX + "S1", PREFIX + "R1")
    published, *_ = services.publish_version(version.pk)
    WebhookDelivery.objects.update(ok=False, status_code=None, last_error="down",
                                   next_attempt_at=None)
    call_command("webhook_retry")  # dry-run default
    out = capsys.readouterr().out
    assert f"{PREFIX}SEM/{PREFIX}DEPT" in out
    delivery = WebhookDelivery.objects.get(event__version=published)
    assert delivery.ok is False, "dry-run must not send"
    call_command("webhook_retry", "--confirm")
    delivery.refresh_from_db()
    assert delivery.ok is True and delivery.status_code == 200


# --- P1.8: solve telemetry ---------------------------------------------------

def test_solve_and_store_records_solve_run(monkeypatch):
    version = _seed()
    rows = [{"session_id": PREFIX + "S1", "day": 0, "start": "09:00",
             "end": "10:00", "room_id": PREFIX + "R1"}]
    monkeypatch.setattr("solver.engine.solve_current",
                        lambda request, engine=None: {"assignments": rows, "conflicts": []})
    placed, conflicts = solve_and_store(version)
    assert placed == 1 and conflicts == 0
    run = SolveRun.objects.get(version=version)
    assert run.status == "solved" and run.placed == 1 and run.conflicts == 0
    assert run.department is None
    assert run.session_count == 1 and run.room_count == 1
    assert run.engine in ("greedy", "cpsat", "heuristic") and run.runtime_ms >= 0
    assert len(run.input_hash) == 64


def test_solve_run_infeasible_status_recorded(monkeypatch):
    version = _seed()
    monkeypatch.setattr("solver.engine.solve_current",
                        lambda request, engine=None: {"assignments": [], "conflicts": ["over-constrained"]})
    placed, conflicts = solve_and_store(version)
    assert (placed, conflicts) == (0, 1)
    assert SolveRun.objects.get(version=version).status == "infeasible"


def test_telemetry_failure_never_breaks_the_solve(monkeypatch):
    version = _seed()
    rows = [{"session_id": PREFIX + "S1", "day": 0, "start": "09:00",
             "end": "10:00", "room_id": PREFIX + "R1"}]
    monkeypatch.setattr("solver.engine.solve_current",
                        lambda request, engine=None: {"assignments": rows, "conflicts": []})
    monkeypatch.setattr(SolveRun.objects, "create", lambda **kw: 1 / 0)
    placed, _ = solve_and_store(version)
    assert placed == 1 and version.assignments.count() == 1


def test_draft_grid_shows_solve_run_history(monkeypatch):
    """P1.10 — telemetry is not just recorded, it is readable where the solve
    happens: the per-version draft page lists the runs with outcome and
    reproducibility data, and an honest empty state before any run exists."""
    from django.contrib.auth.models import User
    from django.test import Client

    version = _seed()
    client = Client()
    client.force_login(User.objects.create_superuser("p18-grid-admin", password="x"))
    response = client.get(f"/drafts/{version.pk}/")
    assert response.status_code == 200
    assert "No solve runs recorded" in response.content.decode()

    rows = [{"session_id": PREFIX + "S1", "day": 0, "start": "09:00",
             "end": "10:00", "room_id": PREFIX + "R1"}]
    monkeypatch.setattr("solver.engine.solve_current",
                        lambda request, engine=None: {"assignments": rows, "conflicts": []})
    solve_and_store(version)
    run = SolveRun.objects.get(version=version)
    body = client.get(f"/drafts/{version.pk}/").content.decode()
    assert "Solve history for this version" in body
    assert run.engine in body and run.status in body
    assert run.input_hash[:8] in body


# --- P1.5 end-to-end: an applied extra class leaves the right paper trail ----

def test_applied_extra_class_persists_rows_and_records_its_own_event_type():
    """Form -> event -> solver repair -> draft rows -> DisruptionEvent, all
    agreeing on `extra_class` (never mislabeled as a teacher absence)."""
    from django.core.management import call_command

    from scheduler.models_assignments import DisruptionEvent
    from scheduler.reschedule_api import apply

    call_command("seed_mock")
    version = TimetableVersion.objects.filter(state="published").order_by("-id").first()
    before = version.assignments.count()
    draft, stats = apply([{
        "kind": "extra_class",
        "session": {
            "id": "S-EXTRA-TEST", "course": "Extra Session", "teacher_id": "T-ANY",
            "duration_min": 60, "is_merged": False, "section_ids": ["SEC-1"],
            "combined_strength": 30, "required_room_type": None,
        },
    }], created_by="p1-test")
    assert draft.state == "draft"
    assert draft.assignments.count() == before + 1, "the extra class places exactly one new block"
    assert draft.assignments.filter(session_id="S-EXTRA-TEST").exists()
    event = DisruptionEvent.objects.get(version=draft)
    assert event.event_type == "extra_class"
    assert event.scope == {"session_ids": ["S-EXTRA-TEST"], "teacher_ids": ["T-ANY"]}
