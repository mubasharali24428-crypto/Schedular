"""Phase 5.1 — the publish race handled by a lock, not an IntegrityError accident.

`publish_version` has always carried `select_for_update()` on the version row
and documented it as inert on SQLite; the conditional unique index was the half
that actually caught the race. On Postgres the lock becomes real, and this
module adds the piece row locks alone cannot give: a TRANSACTION-SCOPED
ADVISORY LOCK on the term, taken before any row is read, so two concurrent
publishes for the same (semester, department) serialize at the door — the
loser waits, then sees the winner's `state="published"` and takes the friendly
refusal path instead of relying on the unique index to reject it.

SQLite: `pg_advisory_xact_lock` does not exist, so `term_lock` is a documented
no-op there and the IntegrityError backstop stays load-bearing (vendor matrix
in `supports_publish_locks`). The helper never raises for an unsupported
vendor — the backstop already covers that world.
"""
from __future__ import annotations

import logging
from hashlib import sha256

from django.db import connections

log = logging.getLogger("scheduler.dblocks")


def supports_publish_locks(using: str = "default") -> bool:
    """True when this backend actually locks: Postgres row locks + advisory
    locks. SQLite documents `has_select_for_update = False` — everything here
    is inert there and the unique-index backstop protects the publish."""
    connection = connections[using]
    return connection.vendor == "postgresql"


def term_lock(semester: str, department: str, using: str = "default") -> bool:
    """Serialize publishes for one term inside the CALLER's transaction.

    Takes `pg_advisory_xact_lock` over a stable hash of the term key, so all
    writers for the same term converge on one lock while different terms never
    contend. The lock releases at transaction end (commit or rollback) — there
    is no unlock to forget. Returns True when a lock was actually taken; False
    means "no advisory locks on this vendor" (SQLite), never an error.
    """
    connection = connections[using]
    if connection.vendor != "postgresql":
        return False
    if not connection.in_atomic_block:
        raise RuntimeError("term_lock requires an active transaction")
    key = sha256(f"publish:{semester}:{department}".encode("utf-8")).digest()[:8]
    key_int = int.from_bytes(key, "big") - (1 << 63)  # pg bigint range, stable per term
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [key_int])
    return True
