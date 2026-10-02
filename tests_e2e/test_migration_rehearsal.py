"""A5 P86 — migration rehearsal on a prod-like DB copy (rehearsal log).

Two drills, both on scratch copies (live db.sqlite3 is never touched):
1. Fresh scratch DB migrates from zero with no errors.
2. A file copy of the current dev DB migrates cleanly (no-op) with identical
   row counts before/after — the prod-upgrade path in miniature.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile

TABLES = ("scheduler_room", "scheduler_session", "scheduler_section",
          "scheduler_timetableversion", "scheduler_assignment",
          "scheduler_changerequest", "scheduler_auditlog",
          "scheduler_disruptionevent", "scheduler_roomwindow", "scheduler_appuser")


def row_counts(path):
    connection = sqlite3.connect(path)
    try:
        return {table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in TABLES}
    finally:
        connection.close()


def run_manage(*args, cwd):
    proc = subprocess.run([sys.executable, "manage.py", *args],
                          capture_output=True, text=True, timeout=300,
                          cwd=cwd, env={**os.environ, "DJANGO_DEBUG": "1"})
    assert proc.returncode == 0, proc.stderr
    return proc


def make_scratch_tree(scratch):
    for name in ("manage.py", "config", "scheduler", "solver", "ai", "export",
                 "templates", "static", "requirements.txt"):
        source = os.path.join(os.getcwd(), name)
        target = scratch / name
        if os.path.isdir(source):
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)


def test_fresh_scratch_db_migrates_from_zero(tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    make_scratch_tree(scratch)
    run_manage("migrate", "--noinput", cwd=scratch)
    assert run_manage("makemigrations", "--check", "--dry-run", cwd=scratch).returncode == 0


def test_prod_copy_migrates_with_row_parity(tmp_path):
    scratch = tmp_path / "prod"
    scratch.mkdir()
    make_scratch_tree(scratch)
    live = os.path.join(os.getcwd(), "db.sqlite3")
    shutil.copy2(live, scratch / "db.sqlite3")
    before = row_counts(os.path.join(os.getcwd(), "db.sqlite3"))
    assert sum(before.values()) > 0, "rehearsal needs a seeded DB copy"
    run_manage("migrate", "--noinput", cwd=scratch)
    after = row_counts(scratch / "db.sqlite3")
    assert after == before
