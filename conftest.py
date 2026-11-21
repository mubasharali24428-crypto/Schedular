import pytest
import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_dev")
# Tests must not append to the real logs/ (it grew to 26 MB): log into a throwaway dir.
os.environ.setdefault("DJANGO_LOG_DIR", __import__("tempfile").mkdtemp(prefix="sched-test-logs-"))

# --- TEMP CI DIAGNOSTIC (2026-11-21) — REMOVE AFTER ROOT-CAUSE ----------------
# The CI SQLite job loses db.sqlite3's tables somewhere mid-suite (the pilot
# dry-run script then crashes with "no such table: scheduler_room"), but the
# loss never reproduces locally. This watcher logs the repo-root db's table
# count at every test boundary, only when it changes; ci.yml uploads the log
# as an artifact. Delete this block + the upload step once the culprit is named.
import sqlite3 as _sqlite3
from pathlib import Path as _Path

_PROBE_DB = _Path(__file__).resolve().parent / "db.sqlite3"
_probe_state = {"count": None}


def _probe_tables(label: str) -> None:
    try:
        con = _sqlite3.connect(str(_PROBE_DB))
        row = con.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()
        con.close()
        count = row[0] if row else -1
    except Exception as exc:  # noqa: BLE001 — diagnostics only
        count = f"err:{type(exc).__name__}"
    if count != _probe_state["count"]:
        _probe_state["count"] = count
        with open("ci_table_probe.log", "a") as fh:
            fh.write(f"PROBE tables={count} at {label}\n")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):  # noqa: ARG001
    _probe_tables(item.nodeid)
    yield
# --- END TEMP CI DIAGNOSTIC ---------------------------------------------------

# Shared fixtures will be added by the next agent


@pytest.fixture(autouse=True)
def _clean_cache_per_test():
    """Every test starts from an empty cache, matching the DB's per-test reset.

    The default cache is a file cache under .cache/ and outlives every test DB
    (see the note in test_phase5_hardening): state left by a previous test or
    run — login-throttle lists, AI tool tokens, LLM budgets — is keyed by
    repeating primary keys and sliding windows measured in wall-clock seconds,
    so it would throttle tests that never touched the feature. Tests may still
    clear explicitly for self-documentation."""
    from django.core.cache import cache

    cache.clear()


@pytest.fixture
def live_db():
    """Path of the dev db.sqlite3, but only when it is migrated.

    A fresh checkout has no file, and CI's `makemigrations --check` leaves an empty one:
    both mean "nothing to drill", so skip. A migrated-but-flushed DB still reaches the
    test and fails there, which is the re-seed signal the drills exist to give.
    """
    import sqlite3
    from pathlib import Path

    path = Path(__file__).resolve().parent / "db.sqlite3"
    if path.exists():
        # immutable: a plain read-only open of a WAL-mode DB leaves -wal/-shm files beside it
        con = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
        try:
            migrated = con.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'scheduler_room'"
            ).fetchone()
        finally:
            con.close()
        if migrated:
            return path
    pytest.skip("no migrated dev db.sqlite3 (fresh checkout) — drill needs a seeded DB")
