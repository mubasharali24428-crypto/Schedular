"""Phase 4 — data integrity: ERP drift queue (4.4), room-centric ICS/CSV (4.6),
the audit viewer with chain status (4.7), external chain anchoring (4.8),
backup restore verification (4.9) and the read-only mode flag (4.10).
"""
from __future__ import annotations

import io
import sqlite3

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import Client, override_settings
from django.urls import reverse

from scheduler.models import Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog, audit_entry
from scheduler.models_erp import ErpDrift
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion

pytestmark = pytest.mark.django_db

PREFIX = "P4I-"

sqlite_only = pytest.mark.skipif(connection.vendor != "sqlite", reason="verify_backup is SQLite-only until Phase 5")
DEPT = PREFIX + "DEPT"


def _admin(username="p4i-admin"):
    user = User.objects.create_user(username, password="x")
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    user.is_staff = True
    user.save()
    return user


def _published_world():
    """Draft-first: S1 Mon 09:00-10:00 @ HALL, S2 Mon 10:00-11:00 @ SNUG."""
    Room.objects.get_or_create(code=PREFIX + "HALL", defaults={
        "capacity": 100, "type": "theory", "home_dept": DEPT})
    Room.objects.get_or_create(code=PREFIX + "SNUG", defaults={
        "capacity": 30, "type": "theory", "home_dept": DEPT})
    for code in (PREFIX + "A", PREFIX + "B"):
        Section.objects.get_or_create(code=code, semester=PREFIX + "SEM",
                                      defaults={"department": DEPT})
    Session.objects.get_or_create(code=PREFIX + "S1", defaults={
        "course": "P4I Algebra", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "A"], "teacher": "Prof One"})
    Session.objects.get_or_create(code=PREFIX + "S2", defaults={
        "course": "P4I Physics", "duration_min": 60, "combined_strength": 20,
        "section_ids": [PREFIX + "B"], "teacher": "Prof Two"})
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=DEPT,
                                              state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "HALL")
    Assignment.objects.create(version=version, session_id=PREFIX + "S2", day=0,
                              start="10:00", end="11:00", room_id=PREFIX + "SNUG")
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    return version


def _erp_csv(tmp_path, rows: list) -> str:
    path = tmp_path / "erp.csv"
    lines = ["entity,code,erp_id"] + [f"{entity},{code},{erp}" for entity, code, erp in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


# --- 4.4: ERP drift -------------------------------------------------------------

def test_erp_sync_check_record_opens_and_clears_drift(tmp_path):
    Room.objects.create(code=PREFIX + "R1", capacity=10, type="theory", home_dept=DEPT)
    Room.objects.create(code=PREFIX + "R2", capacity=10, type="theory", home_dept=DEPT,
                        erp_id="OLD-2")
    Room.objects.create(code=PREFIX + "R3", capacity=10, type="theory", home_dept=DEPT,
                        erp_id="SAME-3")
    # R1 missing an erp_id, R2 disagrees with ERP, R3 agrees, R4 is ERP-only.
    path = _erp_csv(tmp_path, [("room", PREFIX + "R2", "NEW-2"),
                               ("room", PREFIX + "R3", "SAME-3"),
                               ("room", PREFIX + "R4", "ERP-4")])
    out = io.StringIO()
    call_command("erp_sync_check", path, "--record", stdout=out)
    kinds = {(d.entity, d.code, d.kind) for d in ErpDrift.objects.filter(status="open")}
    assert (("room", PREFIX + "R1", "missing") in kinds
            and ("room", PREFIX + "R2", "mismatch") in kinds
            and ("room", PREFIX + "R4", "orphan") in kinds)
    assert not any(code == PREFIX + "R3" for _, code, _ in kinds)
    # A rescan where R1 got its erp_id closes the stale open row.
    Room.objects.filter(code=PREFIX + "R1").update(erp_id="NEW-1")
    path2 = _erp_csv(tmp_path, [("room", PREFIX + "R1", "NEW-1"),
                                ("room", PREFIX + "R2", "NEW-2"),
                                ("room", PREFIX + "R3", "SAME-3")])
    call_command("erp_sync_check", path2, "--record", stdout=out)
    assert not ErpDrift.objects.filter(status="open", code=PREFIX + "R1").exists()
    assert ErpDrift.objects.filter(code=PREFIX + "R1", status="resolved",
                                   resolution="cleared on rescan").exists()


def test_drift_resolve_apply_and_ignore():
    _admin()
    _published_world()
    mismatch = ErpDrift.objects.create(entity="session", code=PREFIX + "S1",
                                       kind="mismatch", db_value="OLD", erp_value="ERP-1")
    orphan = ErpDrift.objects.create(entity="room", code=PREFIX + "GHOST",
                                     kind="orphan", erp_value="ERP-9")
    client = Client()
    client.force_login(User.objects.get(username="p4i-admin"))
    # Orphans cannot be applied — there is no DB row to write to.
    client.post(reverse("ui:erp_drift_resolve", args=[orphan.pk]),
                {"action": "apply"}, follow=True)
    orphan.refresh_from_db()
    assert orphan.status == "open"
    # Apply writes the ERP value onto our row.
    client.post(reverse("ui:erp_drift_resolve", args=[mismatch.pk]), {"action": "apply"})
    mismatch.refresh_from_db()
    assert mismatch.status == "resolved" and mismatch.resolution == "took ERP value"
    assert Session.objects.get(code=PREFIX + "S1").erp_id == "ERP-1"
    # Ignore closes without writing.
    client.post(reverse("ui:erp_drift_resolve", args=[orphan.pk]), {"action": "ignore"})
    orphan.refresh_from_db()
    assert orphan.status == "ignored"
    page = client.get(reverse("ui:erp_drift_page"))
    assert "No open drift" in page.content.decode()  # resolved rows leave the queue
    assert not ErpDrift.objects.filter(status="open").exists()


def test_missing_erp_id_retains_and_applies_the_export_value(tmp_path):
    admin = _admin("p4i-erp-admin")
    room = Room.objects.create(code=PREFIX + "ERP", capacity=10, type="theory",
                               home_dept=DEPT)
    path = _erp_csv(tmp_path, [("room", room.code, "ERP-ROOM-1")])
    call_command("erp_sync_check", path, "--record", stdout=io.StringIO())
    drift = ErpDrift.objects.get(entity="room", code=room.code, kind="missing", status="open")
    assert drift.erp_value == "ERP-ROOM-1"
    client = Client()
    client.force_login(admin)
    client.post(reverse("ui:erp_drift_resolve", args=[drift.pk]), {"action": "apply"})
    room.refresh_from_db()
    assert room.erp_id == "ERP-ROOM-1"


def test_drift_apply_rolls_back_if_its_audit_write_fails(monkeypatch):
    admin = _admin("p4i-erp-atomic")
    room = Room.objects.create(code=PREFIX + "ERP-ATOMIC", capacity=10,
                               type="theory", home_dept=DEPT)
    drift = ErpDrift.objects.create(entity="room", code=room.code, kind="missing",
                                    erp_value="ERP-ATOMIC-1")
    client = Client()
    client.force_login(admin)

    def fail_audit(*args, **kwargs):
        raise RuntimeError("simulated audit failure")

    monkeypatch.setattr("scheduler.views_ui.audit", fail_audit)
    with pytest.raises(RuntimeError, match="simulated"):
        client.post(reverse("ui:erp_drift_resolve", args=[drift.pk]), {"action": "apply"})
    room.refresh_from_db()
    drift.refresh_from_db()
    assert room.erp_id is None and drift.status == "open"


# --- 4.6: room-centric ICS/CSV --------------------------------------------------

def test_room_token_roundtrip_and_salt_separation():
    from scheduler.ics_tokens import room_from, room_token_for, teacher_from, token_for
    token = room_token_for(PREFIX + "HALL")
    assert room_from(token) == PREFIX + "HALL"
    assert teacher_from(token) is None  # a room token never unsigns as a teacher
    assert room_from(token_for(PREFIX + "HALL")) is None  # and vice versa
    assert room_from("garbage") is None


def test_room_ics_subscribed_view_filters_to_the_room():
    _published_world()
    from scheduler.ics_tokens import room_token_for
    client = Client()
    response = client.get(f"/room/ics/{room_token_for(PREFIX + 'HALL')}/")
    assert response.status_code == 200
    body = response.content.decode()
    assert "BEGIN:VEVENT" in body and PREFIX + "HALL" in body
    assert body.count("BEGIN:VEVENT") == 1  # S2 is in SNUG, not this feed
    assert client.get("/room/ics/not-a-token/").status_code == 404


def test_export_csv_room_filter():
    _published_world()
    client = Client()
    client.force_login(_admin("p4i-csv"))
    whole = client.get(reverse("ui:export_csv")).content.decode()
    filtered = client.get(reverse("ui:export_csv"), {"room": PREFIX + "HALL"}).content.decode()
    assert PREFIX + "SNUG" in whole
    assert PREFIX + "SNUG" not in filtered and PREFIX + "HALL" in filtered


def test_export_csv_room_filter_also_applies_to_draft_solves(monkeypatch):
    Room.objects.create(code=PREFIX + "DRAFT-A", capacity=10, type="theory", home_dept=DEPT)
    Room.objects.create(code=PREFIX + "DRAFT-B", capacity=10, type="theory", home_dept=DEPT)
    Session.objects.create(code=PREFIX + "DRAFT-S", course="Draft", duration_min=60,
                           combined_strength=5, section_ids=[PREFIX + "A"])
    monkeypatch.setattr("solver.engine.solve_current", lambda payload: {
        "assignments": [
            {"session_id": "A", "day": 0, "start": "09:00", "end": "10:00",
             "room_id": PREFIX + "DRAFT-A"},
            {"session_id": "B", "day": 0, "start": "10:00", "end": "11:00",
             "room_id": PREFIX + "DRAFT-B"},
        ], "conflicts": [], "score": 0,
    })
    client = Client()
    client.force_login(_admin("p4i-draft-csv"))
    body = client.get(reverse("ui:export_csv"), {"room": PREFIX + "DRAFT-A"}).content.decode()
    assert PREFIX + "DRAFT-A" in body and PREFIX + "DRAFT-B" not in body


# --- 4.7: audit viewer ------------------------------------------------------------

def test_audit_page_search_and_chain_ok():
    _admin()
    AuditLog.objects.create(**audit_entry(actor="tester", action="probe",
                                          entity="Room", entity_id=PREFIX + "X",
                                          note="nothing to see"))
    client = Client()
    client.force_login(User.objects.get(username="p4i-admin"))
    page = client.get(reverse("ui:audit_page"), {"q": "nothing to see"})
    body = page.content.decode()
    assert "chain verified" in body and "tester" in body
    empty = client.get(reverse("ui:audit_page"), {"q": "zzz-no-match-zzz"})
    assert "No audit entries match" in empty.content.decode()


def test_audit_page_names_break_and_marks_suspects():
    _admin()
    for i in range(3):
        AuditLog.objects.create(**audit_entry(actor="tester", action=f"probe{i}",
                                              entity="Room", entity_id=str(i)))
    AuditLog.objects.for_retention().filter(action="probe1").update(note="tampered")
    client = Client()
    client.force_login(User.objects.get(username="p4i-admin"))
    body = client.get(reverse("ui:audit_page")).content.decode()
    assert "chain broken" in body
    assert "suspect-row" in body  # rows at/after the break render flagged


# --- 4.8: external chain anchoring -------------------------------------------------

def test_anchor_audit_anchor_then_check(tmp_path):
    anchor = tmp_path / "anchor.jsonl"
    AuditLog.objects.create(**audit_entry(actor="tester", action="probe",
                                          entity="Room", entity_id="1"))
    with override_settings(SCHED_AUDIT_ANCHOR_PATH=str(anchor)):
        # Read the head BEFORE anchoring: the command appends its own audit row,
        # so the head afterwards is that row, not the hash just anchored.
        head_hash = AuditLog.objects.order_by("-pk").values_list("row_hash", flat=True).first()
        call_command("anchor_audit")
        lines = anchor.read_text().splitlines()
        assert len(lines) == 1 and head_hash in lines[0]
        out = io.StringIO()
        call_command("anchor_audit", "--check", stdout=out)
        assert "OK" in out.getvalue()
        # Truncation past the anchor: empty the audit log entirely; the anchor
        # dangles and the check fails loudly (non-zero exit = the cron alert).
        AuditLog.objects.for_retention().delete()
        with pytest.raises(CommandError):
            call_command("anchor_audit", "--check")


def test_anchor_audit_refuses_broken_chain(tmp_path):
    anchor = tmp_path / "anchor.jsonl"
    for i in range(3):
        AuditLog.objects.create(**audit_entry(actor="tester", action=f"probe{i}",
                                              entity="Room", entity_id=str(i)))
    AuditLog.objects.for_retention().filter(action="probe1").update(note="tampered")
    with override_settings(SCHED_AUDIT_ANCHOR_PATH=str(anchor)):
        with pytest.raises(CommandError, match="chain is broken"):
            call_command("anchor_audit")
    assert not anchor.exists()


def test_anchor_print_refuses_a_broken_chain():
    for i in range(2):
        AuditLog.objects.create(**audit_entry(actor="tester", action=f"print{i}",
                                              entity="Room", entity_id=str(i)))
    AuditLog.objects.for_retention().filter(action="print0").update(note="tampered")
    with pytest.raises(CommandError, match="not exporting a tampered head"):
        call_command("anchor_audit", "--print", stdout=io.StringIO())


def test_anchor_check_rejects_invalid_anchor_shape(tmp_path):
    anchor = tmp_path / "anchor.jsonl"
    anchor.write_text('{"head_hash":"short","head_pk":"bad"}\n', encoding="utf-8")
    AuditLog.objects.create(**audit_entry(actor="tester", action="shape",
                                          entity="Room", entity_id="1"))
    with override_settings(SCHED_AUDIT_ANCHOR_PATH=str(anchor)):
        with pytest.raises(CommandError, match="invalid anchor shape"):
            call_command("anchor_audit", "--check")


# --- 4.9: backup restore verification ----------------------------------------------

@sqlite_only
def test_verify_backup_live_snapshot_passes():
    out = io.StringIO()
    call_command("verify_backup", stdout=out)
    assert "RESTORE OK" in out.getvalue()
    assert AuditLog.objects.filter(action="backup_verify").exists()


@sqlite_only
def test_verify_backup_snapshot_contains_uncommitted_in_memory_state(tmp_path):
    from scheduler.management.commands.verify_backup import Command

    room = Room.objects.create(code=PREFIX + "SNAPSHOT", capacity=10,
                               type="theory", home_dept=DEPT)
    snapshot = tmp_path / "snapshot.sqlite3"
    Command()._snapshot(snapshot)
    with sqlite3.connect(snapshot) as db:
        row = db.execute("SELECT code FROM scheduler_room WHERE id = ?", (room.pk,)).fetchone()
    assert row == (room.code,)


@sqlite_only
def test_verify_backup_applies_pending_migrations_to_a_stale_backup(tmp_path):
    from django.db.backends.sqlite3.base import DatabaseWrapper
    from django.db.migrations.executor import MigrationExecutor

    from scheduler.management.commands.verify_backup import Command, _bind_as_default

    backup = tmp_path / "backup.sqlite3"
    Command()._snapshot(backup)
    # Roll the copy one migration back — the shape of a real backup taken one
    # deploy behind the code that restores it. The leaf is read from the
    # migration graph, so this stays valid as new phases add migrations.
    wrapper = DatabaseWrapper({**settings.DATABASES["default"], "NAME": str(backup)})
    wrapper.ensure_connection()
    try:
        with _bind_as_default(wrapper):
            executor = MigrationExecutor(wrapper)
            (leaf,) = executor.loader.graph.leaf_nodes("scheduler")
            parent = next(p for p in executor.loader.graph.node_map[leaf].parents
                          if p[0] == "scheduler")
            executor.migrate([parent])
    finally:
        wrapper.close()
    with sqlite3.connect(backup) as db:
        assert db.execute("SELECT 1 FROM django_migrations WHERE app='scheduler' "
                          "AND name=?", (leaf[1],)).fetchone() is None
    result = Command()._verify_sqlite(backup)
    assert result["probes"] == 5
    out = io.StringIO()
    call_command("verify_backup", "--backup", str(backup), stdout=out)
    assert "RESTORE OK" in out.getvalue()
    with sqlite3.connect(backup) as db:
        assert db.execute("SELECT 1 FROM django_migrations WHERE app='scheduler' "
                          "AND name=?", (leaf[1],)).fetchone() == (1,)


@sqlite_only
def test_verify_backup_rejects_a_hole_in_migration_history(tmp_path):
    from scheduler.management.commands.verify_backup import Command

    backup = tmp_path / "backup.sqlite3"
    Command()._snapshot(backup)
    # Claim everything after 0030 is applied while 0030 itself is missing: no
    # honest deploy produces this, but a crashed or hand-repaired one can. The
    # real `manage.py migrate` refuses it (InconsistentMigrationHistory), and
    # the forwards plan alone would be silently empty — verification must
    # fail the backup instead of reporting migrate-ok.
    with sqlite3.connect(backup) as db:
        for table in ("scheduler_importbatch", "scheduler_importtemplate", "scheduler_erpdrift"):
            db.execute(f"DROP TABLE {table}")
        db.execute("DELETE FROM django_migrations WHERE app='scheduler' "
                   "AND name='0030_phase4_integrity'")
        db.commit()
    with pytest.raises(CommandError, match="is applied before its dependency"):
        call_command("verify_backup", "--backup", str(backup))
    assert AuditLog.objects.filter(action="backup_verify_failed").exists()


@sqlite_only
@pytest.mark.parametrize("contents, message", [
    (b"", "missing required table"),
    (b"not a sqlite database", "restore verification failed"),
])
def test_verify_backup_rejects_empty_or_corrupt_files(tmp_path, contents, message):
    path = tmp_path / "bad.sqlite3"
    path.write_bytes(contents)
    with pytest.raises(CommandError, match=message):
        call_command("verify_backup", "--backup", str(path))
    assert AuditLog.objects.filter(action="backup_verify_failed").exists()


@sqlite_only
def test_verify_backup_missing_file_fails_loudly():
    with pytest.raises(CommandError, match="not found"):
        call_command("verify_backup", "--backup", "/nonexistent/backup.sqlite3")
    assert AuditLog.objects.filter(action="backup_verify_failed").exists()


# --- 4.10: read-only mode -----------------------------------------------------------

def test_read_only_blocks_writes_but_not_reads_or_login():
    _admin()
    _published_world()
    client = Client()
    client.force_login(User.objects.get(username="p4i-admin"))
    with override_settings(SCHED_READ_ONLY=True):
        # Reads stay up, exports included.
        assert client.get(reverse("ui:dashboard")).status_code == 200
        assert client.get(reverse("ui:export_csv")).status_code == 200
        # Any unsafe method anywhere else is 503 — even for admins.
        assert client.post(reverse("ui:rooms"), {"code": "X", "capacity": 1,
                                                 "type": "theory", "home_dept": DEPT}).status_code == 503
        # Health and login keep working so ops can reach the box.
        assert client.get("/healthz/").status_code == 200
        assert client.get("/accounts/login/").status_code == 200
        # The exemption is the login endpoint, not the whole /accounts/ prefix.
        assert client.post("/accounts/logout/").status_code == 503
        assert Client().post("/accounts/login/", {
            "username": "nobody", "password": "wrong"}).status_code != 503
        assert client.put(reverse("ui:rooms"), data="{}",
                          content_type="application/json").status_code == 503
    # Flag off -> same POST goes through the normal path (200/302, not 503).
    assert client.post(reverse("ui:rooms"), {"code": "X", "capacity": 1,
                                             "type": "theory", "home_dept": DEPT}).status_code != 503


def test_read_only_api_writes_get_json_503():
    _admin()
    with override_settings(SCHED_READ_ONLY=True):
        response = Client().post("/api/v1/rooms/", {})
        assert response.status_code == 503
        assert b"read-only" in response.content


def test_audit_page_is_admin_only_and_says_when_it_skips_the_chain(monkeypatch):
    """M-5: the log spans every department, so it is an admin surface; and past
    the ceiling the page must say "not checked" rather than imply it is clean."""
    from django.contrib.auth.models import Group

    from scheduler import views_ui
    from scheduler.models_version import AppUser

    _admin()
    AuditLog.objects.create(**audit_entry(actor="tester", action="probe",
                                          entity="Room", entity_id=PREFIX + "X"))
    hod_group, _ = Group.objects.get_or_create(name="hod")
    hod = User.objects.create_user("p4i-hod", password="P4i-Hod-2026!")
    hod.groups.add(hod_group)
    AppUser.objects.create(user=hod, name="p4i-hod", role="hod", department=DEPT)
    client = Client()
    client.force_login(hod)
    assert client.get(reverse("ui:audit_page")).status_code == 403

    client.force_login(User.objects.get(username="p4i-admin"))
    monkeypatch.setattr(views_ui, "AUDIT_CHAIN_VERIFY_MAX_ROWS", 0)
    body = client.get(reverse("ui:audit_page")).content.decode()
    assert "chain not checked" in body and "verify_audit" in body
