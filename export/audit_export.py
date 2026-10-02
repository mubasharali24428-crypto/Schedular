"""A5 P47 — audit viewer export (Django admin is view-only; CSV is portable)."""
from __future__ import annotations

import csv
import io

HEADER = ["actor", "action", "entity", "entity_id", "ip", "created_at"]


def _get(row, *names):
    if isinstance(row, dict):
        for name in names:
            if name in row:
                return row[name]
        return ""
    for name in names:
        if hasattr(row, name):
            return getattr(row, name)
    return ""


def to_csv(rows) -> str:
    """Audit rows to CSV; empty input yields the header only (build.py idiom).

    Accepts ORM rows (`at`/`ip_address`) or plain dicts (`created_at`/`ip`)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(HEADER)
    for row in rows:
        writer.writerow([
            _get(row, "actor"),
            _get(row, "action"),
            _get(row, "entity"),
            _get(row, "entity_id"),
            _get(row, "ip", "ip_address"),
            _get(row, "created_at", "at"),
        ])
    return buffer.getvalue()
