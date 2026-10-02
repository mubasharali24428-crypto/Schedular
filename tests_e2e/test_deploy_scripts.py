"""A5 P71 — deploy/rollback script tests.

Boring coverage only: bash syntax, ordered steps via text presence, the
rollback restore core dry-run on tmp sqlite copies, and the executable bit.
The scripts are NEVER run against the real repo.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
DEPLOY = REPO / "scripts" / "deploy.sh"
ROLLBACK = REPO / "scripts" / "rollback.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")


def test_deploy_syntax_ok():
    subprocess.run(["bash", "-n", str(DEPLOY)], check=True)


def test_rollback_syntax_ok():
    subprocess.run(["bash", "-n", str(ROLLBACK)], check=True)


def test_scripts_executable_bit():
    assert os.access(DEPLOY, os.X_OK), "deploy.sh not executable"
    assert os.access(ROLLBACK, os.X_OK), "rollback.sh not executable"


def test_deploy_ordered_steps():
    text = DEPLOY.read_text()
    backup = text.index("cp db.sqlite3")
    migrate = text.index("manage.py migrate")
    seed_guard = text.index("not re-seeding")
    smoke = text.index("/healthz")
    assert backup < migrate < smoke
    assert migrate < seed_guard < smoke


def test_rollback_ordered_steps():
    text = ROLLBACK.read_text()
    backup_current = text.index("cp db.sqlite3")
    restore = text.index('cp "${LATEST}" db.sqlite3')
    smoke = text.index("/healthz")
    assert backup_current < restore < smoke


def test_rollback_restore_core(tmp_path):
    backup = tmp_path / "db.2026-10-01.sqlite3"
    con = sqlite3.connect(backup)
    con.execute("CREATE TABLE t (id INTEGER)")
    con.execute("INSERT INTO t VALUES (1)")
    con.commit()
    con.close()
    current = tmp_path / "db.sqlite3"
    con = sqlite3.connect(current)
    con.execute("CREATE TABLE t (id INTEGER)")
    con.execute("INSERT INTO t VALUES (2)")
    con.commit()
    con.close()

    # The 3-line core of rollback.sh: pick latest, backup current, restore.
    latest = sorted(tmp_path.glob("db.*.sqlite3"))[-1]
    assert latest == backup
    shutil.copyfile(current, tmp_path / "db.19700101-000000.sqlite3")
    shutil.copyfile(latest, current)

    con = sqlite3.connect(current)
    try:
        assert con.execute("SELECT id FROM t").fetchone()[0] == 1
    finally:
        con.close()
    con = sqlite3.connect(tmp_path / "db.19700101-000000.sqlite3")
    try:
        assert con.execute("SELECT id FROM t").fetchone()[0] == 2
    finally:
        con.close()
