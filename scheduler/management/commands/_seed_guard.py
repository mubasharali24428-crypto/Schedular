"""One rule for the MOCK-data seeders: never write demo rows into a live DB.

`seed_fall_2026` / `seed_nust_fall2026` already refuse when DEBUG is off unless
`--allow-production` is passed. The three older seeders did not, so a typo'd
command name on the wrong checkout could stamp demo rooms/sessions/teachers into
a pilot database (L-5).

The guard stays out of the test suite's way on purpose: pytest runs with DEBUG
forced off and a disposable database, and seeding that database is exactly what
the tests need. A database is disposable when it is Django's test database, an
in-memory one, or unnamed.
"""
from __future__ import annotations

from django.core.management.base import CommandError


def is_disposable_database(name: str | None) -> bool:
    """True for a database a seeder may always write: test or in-memory."""
    text = str(name or "")
    return (not text
            or ":memory:" in text
            or text.startswith("file:memorydb")
            or text.rsplit("/", 1)[-1].startswith("test_"))


def require_seedable(command: str, *, debug: bool, db_name: str | None,
                     allow_production: bool = False) -> None:
    """Raise `CommandError` for a demo-data seed aimed at a live database."""
    if allow_production or debug or is_disposable_database(db_name):
        return
    raise CommandError(
        f"refusing: {command} writes MOCK demo data and DEBUG is off, which looks "
        "like a production database (re-run with --allow-production to override)"
    )
