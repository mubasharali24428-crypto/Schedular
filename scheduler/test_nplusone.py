"""P75 (A3) — N+1 audit pins: list builders run a constant query budget.

Only one real N+1 existed (sections_context per-code .exists(), fixed in P75
by fetching known codes once). Every other list path was already bulk; these
tests pin the budgets so regressions fail loudly. Repo idiom: plain pytest.
"""
from __future__ import annotations

import os

import django
import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402
from django.test.utils import CaptureQueriesContext  # noqa: E402
from django.db import connection  # noqa: E402

from scheduler import views_ui  # noqa: E402
from scheduler.models import Session  # noqa: E402


@pytest.fixture(scope="module")
def p75_sessions():
    call_command("migrate", verbosity=0)
    created = [
        Session.objects.create(
            code=f"P75-U{i}", course=f"P75 Course {i}", duration_min=60,
            section_ids=[f"P75-UNMAPPED-{i}"], combined_strength=30)
        for i in range(5)
    ]
    yield created
    for session in created:
        session.delete()


def count_queries(func, *args):
    with CaptureQueriesContext(connection) as context:
        func(*args)
    return len(context)


def test_sections_context_budget_constant_in_unmapped_codes(p75_sessions):
    """5 unmapped codes cost the same queries as 1 (was +1 query per code)."""
    with CaptureQueriesContext(connection) as context:
        rows = views_ui.sections_context()
    assert len(context) <= 6, f"sections_context ran {len(context)} queries"
    unmapped = [row for row in rows if row["id"] is None]
    assert len(unmapped) == 5
    assert all(row["semester"] == "—" for row in unmapped)


def test_teacher_rows_runs_three_queries():
    assert count_queries(views_ui.teacher_rows) <= 3


def test_versions_runs_two_queries():
    assert count_queries(views_ui._versions, "draft") <= 2


def test_section_published_counts_runs_four_queries():
    assert count_queries(views_ui._section_published_counts) <= 4
