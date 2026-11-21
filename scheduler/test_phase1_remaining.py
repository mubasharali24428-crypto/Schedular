"""Regression tests for the remaining publication and export audit findings."""
from contextlib import contextmanager
from unittest.mock import patch

import pytest
from django.contrib.auth.models import User
from django.db import connection, transaction
from django.db.models import F
from django.test import Client, override_settings

from scheduler import services
from scheduler.assignments_api import solve_and_store, store_assignments
from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment, PublishedImmutableError, SnapshotVersionConflict
from scheduler.models_publish import PublishEvent, WebhookDelivery
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion

pytestmark = pytest.mark.django_db

EXPORT_PATHS = (
    "/export/csv/", "/export/pdf/", "/export/ics/", "/export/pdf/enhanced/",
    "/export/pdf/download/", "/export/csv/enhanced/",
)


def make_version(department="OWN", state="draft", *, rows=True):
    Room.objects.get_or_create(code="FIX-ROOM", defaults={"capacity": 60, "type": "theory"})
    section, _ = Section.objects.get_or_create(
        code=f"SEC-{department}", defaults={"semester": "FIX", "department": department})
    session, _ = Session.objects.get_or_create(code=f"FIX-{department}", defaults={
        "course": f"Course-{department}", "duration_min": 60, "combined_strength": 30,
        "section_ids": [section.code], "dept": department,
    })
    version = TimetableVersion.objects.create(semester="FIX", department=department)
    if rows:
        Assignment.objects.create(version=version, session_id=session.code, room_id="FIX-ROOM",
                                  day=0, start="09:00", end="10:00")
    if state != "draft":
        version.state = state
        version.save(update_fields=["state"])
    return version


@pytest.fixture
def export_world():
    own = make_version(state="published")
    foreign = make_version("OTHER", "published")  # globally newest on purpose
    # A department HOD, not an admin: the scoping assertions below stay
    # meaningful, and the caller may write — the draft fallback is a writer's
    # preview of unpublished data (M-3), not something every reader may trigger.
    from django.contrib.auth.models import Group

    group, _ = Group.objects.get_or_create(name="hod")
    hod = User.objects.create_user("fix-hod")
    hod.groups.add(group)
    AppUser.objects.create(user=hod, name="fix-hod", department="OWN")
    client = Client()
    client.force_login(hod)
    return client, own, foreign


@pytest.mark.parametrize("path", EXPORT_PATHS)
@pytest.mark.parametrize("query", ("", "?version="))
def test_default_exports_are_department_scoped(export_world, path, query):
    client, _, _ = export_world
    response = client.get(path + query)
    assert response.status_code == 200
    body = response.content.decode()
    assert "FIX-OWN" in body
    assert "FIX-OTHER" not in body
    assert "FIX/OTHER" not in body


@pytest.mark.parametrize("path", EXPORT_PATHS)
def test_own_version_cannot_expose_foreign_rows_from_a_global_solve(export_world, path):
    client, own, _ = export_world
    mixed = make_version()
    Assignment.objects.create(version=mixed, session_id="FIX-OTHER", room_id="FIX-ROOM",
                              day=1, start="09:00", end="10:00")
    own.state = "archived"
    own.save(update_fields=["state"])
    mixed.state = "published"
    mixed.save(update_fields=["state"])
    response = client.get(path)
    assert response.status_code == 200
    assert "FIX-OWN" in response.content.decode()
    assert "FIX-OTHER" not in response.content.decode()


@pytest.mark.parametrize("path", EXPORT_PATHS)
def test_no_own_publication_never_falls_back_to_foreign_snapshot(export_world, path):
    client, own, _ = export_world
    own.state = "archived"
    own.save(update_fields=["state"])
    response = client.get(path)
    assert response.status_code == 200
    assert "FIX-OTHER" not in response.content.decode()


@pytest.mark.parametrize("path", EXPORT_PATHS)
@pytest.mark.parametrize("pin", ("garbage", "999999", "-1"))
def test_invalid_explicit_export_pin_never_falls_back(export_world, path, pin):
    client, _, _ = export_world
    assert client.get(path, {"version": pin}).status_code == 404


@pytest.mark.parametrize("path", EXPORT_PATHS)
def test_unknown_department_exports_fail_closed(export_world, path):
    user = User.objects.create_user("fix-unmapped")
    client = Client()
    client.force_login(user)
    response = client.get(path)
    assert response.status_code == 200
    assert "FIX-OWN" not in response.content.decode()
    assert "FIX-OTHER" not in response.content.decode()


def test_admin_default_export_remains_global(export_world):
    client, _, _ = export_world
    client.force_login(User.objects.create_superuser("fix-admin"))
    response = client.get("/export/csv/")
    assert response.status_code == 200
    assert "FIX-OTHER" in response.content.decode()


@pytest.mark.parametrize("path", ("/export/csv/", "/export/csv/enhanced/"))
def test_live_draft_fallback_only_solves_own_sessions(export_world, path):
    client, own, _ = export_world
    own.state = "archived"
    own.save(update_fields=["state"])
    seen = []

    def solve(request, engine=None):
        seen.extend(s["id"] for s in request["sessions"])
        return {"assignments": [], "conflicts": []}

    with patch("solver.engine.solve_current", solve):
        assert client.get(path).status_code == 200
    assert seen == ["FIX-OWN"]


@pytest.mark.parametrize("method", ("save_out", "save_in", "update_in", "expression_in", "bulk_in", "bulk_out", "upsert_out"))
def test_assignment_moves_cannot_modify_published_snapshots(method):
    published = make_version(state="published")
    draft = make_version("OTHER")
    original = list(Assignment.objects.order_by("pk").values())
    pub_row, draft_row = published.assignments.get(), draft.assignments.get()
    with pytest.raises(PublishedImmutableError):
        if method == "save_out":
            pub_row.version = draft
            pub_row.save(update_fields=["version"])
        elif method == "save_in":
            draft_row.version = published
            draft_row.save(update_fields=["version"])
        elif method == "update_in":
            draft.assignments.update(version_id=published.pk)
        elif method == "expression_in":
            draft.assignments.update(version_id=F("version_id") * 0 + published.pk)
        elif method == "bulk_in":
            draft_row.version = published
            Assignment.objects.bulk_update([draft_row], ["version"])
        elif method == "bulk_out":
            pub_row.version = draft
            Assignment.objects.bulk_update([pub_row], ["version"])
        else:
            pub_row.version = draft
            Assignment.objects.bulk_create([pub_row], update_conflicts=True,
                                           update_fields=["version"], unique_fields=["pk"])
    assert list(Assignment.objects.order_by("pk").values()) == original


def test_expression_destinations_are_rechecked_after_locking(monkeypatch):
    from scheduler import models_assignments

    source, target = make_version(), make_version("OTHER", rows=False)
    published = make_version("THIRD", "published")
    original_lock = models_assignments.locked_assignment_versions
    changed = False

    @contextmanager
    def racing_lock(version_ids, using):
        nonlocal changed
        if not changed:
            changed = True
            source.assignments.update(day=published.pk - target.pk)
        with original_lock(version_ids, using) as versions:
            yield versions

    monkeypatch.setattr(models_assignments, "locked_assignment_versions", racing_lock)
    with pytest.raises(SnapshotVersionConflict):
        source.assignments.update(version_id=F("day") + target.pk)
    assert source.assignments.count() == 1 and published.assignments.count() == 1


@pytest.mark.parametrize("bulk", (False, True))
@pytest.mark.parametrize("rows", (False, True))
def test_parent_deletion_preserves_published_snapshots(bulk, rows):
    published = make_version(state="published", rows=rows)
    pk = published.pk
    with pytest.raises(PublishedImmutableError):
        if bulk:
            TimetableVersion.objects.filter(pk=pk).delete()
        else:
            published.delete()
    assert TimetableVersion.objects.filter(pk=pk).exists()
    assert Assignment.objects.filter(version_id=pk).count() == int(rows)


def test_mixed_parent_bulk_delete_is_atomic():
    draft = make_version()
    published = make_version("OTHER", "published")
    with pytest.raises(PublishedImmutableError):
        TimetableVersion.objects.filter(pk__in=[draft.pk, published.pk]).delete()
    assert TimetableVersion.objects.count() == 2
    assert Assignment.objects.count() == 2


@pytest.mark.parametrize("method", ("create", "save", "update", "bulk_create", "bulk_update", "delete", "query_delete"))
def test_assignment_writes_advance_the_review_revision(method):
    version = make_version()
    before = version.updated_at
    row = version.assignments.get()
    if method == "create":
        Assignment.objects.create(version=version, session_id="NEW", room_id="FIX-ROOM",
                                  day=1, start="09:00", end="10:00")
    elif method == "save":
        row.day = 1
        row.save(update_fields=["day"])
    elif method == "update":
        version.assignments.update(day=1)
    elif method == "bulk_create":
        Assignment.objects.bulk_create([Assignment(version=version, session_id="NEW",
            room_id="FIX-ROOM", day=1, start="09:00", end="10:00")])
    elif method == "bulk_update":
        row.day = 1
        Assignment.objects.bulk_update([row], ["day"])
    elif method == "delete":
        row.delete()
    else:
        version.assignments.all().delete()
    version.refresh_from_db()
    assert version.updated_at > before


def test_assignment_moves_advance_both_draft_revisions():
    source, target = make_version(), make_version("OTHER", rows=False)
    before = source.updated_at, target.updated_at
    source.assignments.update(version=target)
    source.refresh_from_db()
    target.refresh_from_db()
    assert source.updated_at > before[0] and target.updated_at > before[1]


def test_review_revision_increases_even_with_a_frozen_clock():
    version = make_version()
    before = version.updated_at
    with patch("scheduler.models_assignments.timezone.now", return_value=before):
        version.assignments.update(day=1)
    version.refresh_from_db()
    assert version.updated_at > before


def test_snapshot_replacement_invalidates_the_previous_review():
    version = make_version()
    reviewed = version.updated_at.isoformat()
    store_assignments(version, [{"session_id": "FIX-OWN", "room_id": "FIX-ROOM",
                                "day": 2, "start": "11:00", "end": "12:00"}])
    with pytest.raises(services.VersionConflict):
        services.publish_version(version.pk, expected_updated_at=reviewed)
    version.refresh_from_db()
    assert version.state == "draft" and version.assignments.get().day == 2
    assert not PublishEvent.objects.exists()


def test_fresh_empty_draft_can_publish_its_own_solve(monkeypatch):
    version = make_version(rows=False)
    reviewed = version.updated_at.isoformat()
    monkeypatch.setattr("solver.engine.solve_current", lambda request, engine=None: {
        "assignments": [{"session_id": "FIX-OWN", "room_id": "FIX-ROOM", "day": 0,
                         "start": "09:00", "end": "10:00"}], "conflicts": []})
    published, placed, _, _ = services.publish_version(version.pk, expected_updated_at=reviewed)
    assert published.state == "published" and placed == 1
    assert PublishEvent.objects.get().payload["revision"] == published.updated_at.isoformat()


def test_concurrent_snapshot_edit_is_not_overwritten_by_a_solve(monkeypatch):
    version = make_version(rows=False)

    def solve(request, engine=None):
        Assignment.objects.create(version=version, session_id="FIX-OWN", room_id="FIX-ROOM",
                                  day=2, start="11:00", end="12:00")
        return {"assignments": [], "conflicts": []}

    monkeypatch.setattr("solver.engine.solve_current", solve)
    with pytest.raises(SnapshotVersionConflict):
        solve_and_store(version)
    assert version.assignments.get().day == 2


def test_same_empty_draft_published_during_solve_replays_the_winner(monkeypatch):
    version = make_version(rows=False)

    def solve(request, engine=None):
        Assignment.objects.create(version=version, session_id="FIX-OWN", room_id="FIX-ROOM",
                                  day=2, start="11:00", end="12:00")
        services.publish_version(version.pk, idempotency_key="winner")
        return {"assignments": [], "conflicts": []}

    monkeypatch.setattr("solver.engine.solve_current", solve)
    published, placed, _, how = services.publish_version(version.pk, idempotency_key="loser")
    assert published.state == "published" and placed == 1 and how == "idempotent replay"
    assert published.assignments.get().day == 2
    assert PublishEvent.objects.filter(version=version).count() == 1


@pytest.mark.django_db(transaction=True)
@override_settings(SCHED_WEBHOOK_URL="https://erp.example.test/hook", SCHED_WEBHOOK_SECRET="audit")
@pytest.mark.parametrize("rollback", (False, True))
def test_webhook_waits_for_outer_commit_and_is_discarded_on_rollback(monkeypatch, rollback):
    version = make_version()
    sent = []

    def post(body, url=None, secret=None):
        assert not connection.in_atomic_block
        assert PublishEvent.objects.filter(version=version).exists()
        sent.append(body)
        return True, 200, ""

    monkeypatch.setattr("scheduler.webhooks.post_event", post)
    with transaction.atomic():
        with transaction.atomic():
            services.publish_version(version.pk, idempotency_key="outer-commit")
        assert sent == []
        assert not WebhookDelivery.objects.exists()
        if rollback:
            transaction.set_rollback(True)
    version.refresh_from_db()
    assert len(sent) == int(not rollback)
    assert PublishEvent.objects.count() == int(not rollback)
    assert version.state == ("draft" if rollback else "published")
    if not rollback:
        services.publish_version(version.pk, idempotency_key="outer-commit")
        assert len(sent) == 1


@pytest.mark.django_db(transaction=True)
@override_settings(SCHED_WEBHOOK_URL="https://erp.example.test/hook", SCHED_WEBHOOK_SECRET="audit")
def test_webhook_dispatch_failure_keeps_the_committed_outbox_retryable(monkeypatch):
    version = make_version()
    monkeypatch.setattr(services, "dispatch_publish_event", lambda event: 1 / 0)
    published, *_ = services.publish_version(version.pk)
    assert published.state == "published"
    assert PublishEvent.objects.filter(version=published).exists()
    assert not WebhookDelivery.objects.exists()


@pytest.mark.parametrize("path", ("/export/csv/", "/export/csv/enhanced/"))
def test_draft_solve_is_a_writer_tool(path):
    """M-3: a GET must not re-solve the whole DB for every signed-in reader.

    With nothing published, a teacher reads the honest fallback note and the
    solver is never invoked; a writer still gets the draft preview pinned above.
    """
    own = make_version(state="published")
    own.state = "archived"
    own.save(update_fields=["state"])
    teacher = User.objects.create_user("fix-teacher-read-only")
    AppUser.objects.create(user=teacher, name="fix-teacher-read-only", department="OWN")
    client = Client()
    client.force_login(teacher)
    solved = []

    def solve(*args, **kwargs):
        solved.append(1)
        return {"assignments": [], "conflicts": []}

    with patch("solver.engine.solve_current", solve):
        response = client.get(path)
    assert response.status_code == 200
    assert solved == []
    assert "nothing published yet" in response.content.decode()
