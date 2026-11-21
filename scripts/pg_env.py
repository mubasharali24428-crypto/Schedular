#!/usr/bin/env python3
"""Emit PG* env exports (shell-quoted) parsed from DATABASE_URL.

Kept out of backup_pg.sh's inline heredoc so the int-port case that silently
crashed pg_dump (no PG* exported -> localhost, no password) is covered by an
ordinary unit test in the fast gate, not only by the live-Postgres job.

Usage: python3 scripts/pg_env.py [DATABASE_URL]  -> prints export lines, or
       pg_exports(url) for import.
"""
from __future__ import annotations

import os
import sys
import urllib.parse as up


def _q(v):
    # port arrives from urlparse as an int; everything else is str or None.
    # An empty password must stay "" (not collapse to None), so test for
    # None rather than falsiness.
    return str(v if v is not None else "").replace("'", "'\\''")


def pg_exports(database_url):
    u = up.urlparse(database_url)
    return [
        f"export PGHOST='{_q(u.hostname)}'",
        f"export PGPORT='{_q(u.port)}'",
        f"export PGUSER='{_q(u.username)}'",
        f"export PGPASSWORD='{_q(u.password)}'",
        f"export PGDATABASE='{_q((u.path or '').lstrip('/'))}'",
    ]


if __name__ == "__main__":
    url = sys.argv[1] if len(sys.argv) > 1 else os.environ["DATABASE_URL"]
    for line in pg_exports(url):
        print(line)
