"""A5 P66 — SQLite backup/restore drill on a COPY; the live dev DB is only ever read."""
from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

DB = Path(__file__).resolve().parent.parent / "db.sqlite3"


def _counts(path: Path) -> dict[str, int]:
    con = sqlite3.connect(path)
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master"
            " WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY 1")]
        return {t: con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                for t in tables}
    finally:
        con.close()


def _published_snapshot(path: Path) -> tuple[int, int]:
    con = sqlite3.connect(path)
    try:
        pub = con.execute(
            "SELECT COUNT(*) FROM scheduler_timetableversion"
            " WHERE state='published'").fetchone()[0]
        rows = con.execute("SELECT COUNT(*) FROM scheduler_assignment").fetchone()[0]
        return pub, rows
    finally:
        con.close()


def test_backup_restore_parity(tmp_path):
    if not DB.exists():
        pytest.skip("no dev db.sqlite3 (fresh checkout) — drill needs a seeded DB")
    backup = tmp_path / "db.backup.sqlite3"
    # Quiesce assumption: no writers run during the drill, so a plain file
    # copy is a consistent snapshot (SQLite hot-copy safe when quiescent).
    shutil.copyfile(DB, backup)  # read-only on the live DB; all writes stay in tmp_path
    before = _counts(backup)
    assert before, "backup copy has no tables"
    pub_before, asg_before = _published_snapshot(backup)
    assert pub_before >= 1, "no published version in backup"
    assert asg_before >= 1, "no stored assignments in backup"
    restored = tmp_path / "db.restored.sqlite3"
    shutil.copyfile(backup, restored)  # the restore step: copy back over a fresh file
    assert _counts(restored) == before
    assert _published_snapshot(restored) == (pub_before, asg_before)
