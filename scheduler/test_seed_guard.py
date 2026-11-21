"""L-5 — demo seeders refuse a live database, but never a test one."""
import pytest
from django.core.management.base import CommandError

from scheduler.management.commands._seed_guard import is_disposable_database, require_seedable


@pytest.mark.parametrize("name,disposable", [
    (":memory:", True),
    ("file:memorydb_default?mode=memory&cache=shared", True),
    ("", True),
    (None, True),
    ("/srv/app/db/test_scheduler.sqlite3", True),
    ("/srv/app/db/scheduler.sqlite3", False),
    ("scheduler", False),
])
def test_is_disposable_database(name, disposable):
    assert is_disposable_database(name) is disposable


def test_guard_refuses_a_debug_off_live_database():
    with pytest.raises(CommandError, match="--allow-production"):
        require_seedable("seed_mock", debug=False, db_name="/srv/app/db/scheduler.sqlite3")


@pytest.mark.parametrize("debug,name,allow", [
    (True, "/srv/app/db/scheduler.sqlite3", False),   # local development
    (False, ":memory:", False),                      # disposable
    (False, "/srv/app/db/scheduler.sqlite3", True),  # explicit override
])
def test_guard_permits_the_documented_cases(debug, name, allow):
    require_seedable("seed_mock", debug=debug, db_name=name, allow_production=allow)
