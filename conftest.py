import pytest
import os

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings_dev")
# Tests must not append to the real logs/ (it grew to 26 MB): log into a throwaway dir.
os.environ.setdefault("DJANGO_LOG_DIR", __import__("tempfile").mkdtemp(prefix="sched-test-logs-"))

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
