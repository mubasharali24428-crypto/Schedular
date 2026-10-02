"""A5 P87 — rollback drill (publish rollback + code rollback), drill log.

Publish rollback: publishing supersedes (never deletes), so rolling back a
bad publish = re-publishing the archived version — its snapshot must be
byte-identical. Code rollback: scripts/rollback.sh restores the latest backup
over db.sqlite3 on a scratch tree against a live scratch server.
"""

from __future__ import annotations

import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import pytest  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402

from scheduler.models_version import TimetableVersion  # noqa: E402
from scheduler.assignments_api import solve_and_store  # noqa: E402


@pytest.fixture(scope="module")
def seeded():
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    yield


@pytest.fixture()
def admin_client():
    client = Client()
    User.objects.filter(username="rb-admin").delete()
    user = User.objects.create_superuser("rb-admin", password="Rb-Admin-2026!")
    client.force_login(user)
    yield client
    client.logout()
    User.objects.filter(username="rb-admin").delete()


def _rows(version):
    return sorted((a.session_id, a.day, a.start, a.end, a.room_id, a.part_index)
                  for a in version.assignments.all())


def test_publish_rollback_republishes_archived_snapshot(seeded, admin_client):
    old = TimetableVersion.objects.filter(state="published").order_by("-id").first()
    assert old is not None
    old_rows = _rows(old)
    draft = TimetableVersion.objects.create(
        semester=old.semester, department=old.department, state="draft")
    try:
        solve_and_store(draft)
        assert admin_client.post(f"/publish/{draft.pk}/").status_code == 204
        old.refresh_from_db()
        assert old.state == "archived"
        assert _rows(old) == old_rows, "supersede must never touch archived rows"
        # Rollback: re-publish the archived version.
        assert admin_client.post(f"/publish/{old.pk}/").status_code == 204
        old.refresh_from_db()
        assert old.state == "published"
        assert _rows(old) == old_rows
    finally:
        draft.delete()


def _wait_for_probe(url, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if urllib.request.urlopen(url, timeout=2).status == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def test_code_rollback_restores_latest_backup(tmp_path):
    scratch = tmp_path / "code"
    scratch.mkdir()
    for name in ("manage.py", "config", "scheduler", "solver", "ai", "export",
                 "templates", "static", "requirements.txt", "scripts"):
        source = Path.cwd() / name
        target = scratch / name
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
    env = {**os.environ, "DJANGO_DEBUG": "1"}
    subprocess.run([sys.executable, "manage.py", "migrate", "--noinput"],
                   check=True, capture_output=True, env=env, cwd=scratch, timeout=300)
    subprocess.run([sys.executable, "manage.py", "seed_mock"],
                   check=True, capture_output=True, env=env, cwd=scratch, timeout=300)
    backups = scratch / "backups"
    backups.mkdir()
    shutil.copy2(scratch / "db.sqlite3", backups / "db.good.sqlite3")
    # "Bad deploy" state: a valid but EMPTY db (zero rows). A corrupted file
    # would kill runserver at boot (Django 5 opens the DB during startup),
    # which is a different failure than a bad deploy.
    empty = scratch / "db.empty.sqlite3"
    shutil.copy2(scratch / "db.sqlite3", empty)
    connection = sqlite3.connect(empty)
    try:
        tables = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        for table in tables:
            connection.execute(f"DELETE FROM {table}")
        connection.commit()
    finally:
        connection.close()
    shutil.copy2(empty, scratch / "db.sqlite3")
    server = subprocess.Popen(
        [sys.executable, "manage.py", "runserver", "127.0.0.1:8001", "--noreload"],
        env=env, cwd=scratch, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        assert _wait_for_probe("http://127.0.0.1:8001/healthz"), "scratch server never came up"
        proc = subprocess.run(["bash", str(scratch / "scripts" / "rollback.sh")],
                              capture_output=True, text=True, timeout=120)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert (scratch / "db.sqlite3").read_bytes() == (backups / "db.good.sqlite3").read_bytes()
    finally:
        server.terminate()
