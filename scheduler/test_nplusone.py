"""P75 (A3) — N+1 audit pins: list builders run a constant query budget.

Only one real N+1 existed (sections_context per-code .exists(), fixed in P75
by fetching known codes once). Every other list path was already bulk; these
tests pin the budgets so regressions fail loudly. Repo idiom: plain pytest.

2026-10-03 (P42 follow-up): the budgets are measured through the REAL call
path. `teacher_rows()` / `_versions(...)` gained a `user` parameter and
`user=None` deliberately fails closed to zero rows, so the old no-argument
budget tests measured an empty workload (teacher_rows: 1 query / 0 rows,
_versions: 0 queries / 0 rows) and asserted almost nothing. These tests now
pass a department-scoped HOD user with rows to return. Measured real cost:
teacher_rows = 4 queries, _versions = 3 queries. The old ceilings (3 / 2)
were set against the no-argument call and are superseded; the +2 / +1 delta
is the constant per-request role + department resolution (one `groups.all()`
lookup, one `AppUser` profile lookup) -- NOT an N+1, so the property this
file pins (constant, independent of row count) still holds. The fail-closed
`user=None` default is pinned separately by
test_dept_authz.py::test_the_helpers_fail_closed_on_their_default_argument.
"""
from __future__ import annotations

import pytest

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test.utils import CaptureQueriesContext
from django.db import connection

from scheduler import views_ui
from scheduler.models import ChangeRequest, Session
from scheduler.models_version import AppUser, TimetableVersion

User = get_user_model()

pytestmark = pytest.mark.django_db


@pytest.fixture
def p75_sessions():
    created = [
        Session.objects.create(
            code=f"P75-U{i}", course=f"P75 Course {i}", duration_min=60,
            section_ids=[f"P75-UNMAPPED-{i}"], combined_strength=30)
        for i in range(5)
    ]
    return created


@pytest.fixture
def scoped_user():
    """A HOD-shaped user with rows to return: the "hod" group resolves
    the caller's role and the linked AppUser row carries a department,
    so `teacher_rows()` / `_versions()` take the real department-scoped
    path (the path every production call site passes `request.user`
    through). A freshly-fetched instance stands in for `request.user`:
    production gets a fresh one per request, so no related-manager
    cache is warm."""
    hod_group, _ = Group.objects.get_or_create(name="hod")
    hod = User.objects.create_user("P75B-hod")
    hod.groups.add(hod_group)
    AppUser.objects.create(user=hod, name="P75B-hod", department="CSE")
    AppUser.objects.create(name="P75B-cseT", role="teacher", department="CSE",
                           erp_id="ERP-P75B-CSE")
    AppUser.objects.create(name="P75B-mechT", role="teacher", department="MECH",
                           erp_id="ERP-P75B-MECH")
    ChangeRequest.objects.create(teacher="P75B-cseT")
    TimetableVersion.objects.create(semester="P75B1", department="CSE", state="draft")
    TimetableVersion.objects.create(semester="P75B1", department="MECH", state="draft")
    return User.objects.get(pk=hod.pk)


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


def test_teacher_rows_runs_four_queries(scoped_user):
    """Real scoped path: 1 role lookup + 1 profile lookup + 1 teacher-rows
    query + 1 change-request count query. Constant in the number of
    teachers and requests (superseded ceiling: 3, set against a no-arg
    call that returned zero rows)."""
    with CaptureQueriesContext(connection) as context:
        rows = views_ui.teacher_rows(scoped_user)
    assert len(context) <= 4, f"teacher_rows ran {len(context)} queries"
    # Non-vacuous: the scoped call returns the caller's own department's
    # rows and never the other department's.
    erps = {row["erp_id"] for row in rows}
    assert "ERP-P75B-CSE" in erps, "budget measured against zero rows is vacuous"
    assert "ERP-P75B-MECH" not in erps


def test_versions_runs_three_queries(scoped_user):
    """Real scoped path: 1 role lookup + 1 profile lookup + 1 version-list
    query. Constant in the number of versions (superseded ceiling: 2, set
    against a no-arg call that returned zero rows)."""
    with CaptureQueriesContext(connection) as context:
        rows = views_ui._versions("draft", scoped_user)
    assert len(context) <= 3, f"_versions ran {len(context)} queries"
    names = {row["name"] for row in rows}
    assert "P75B1/CSE" in names, "budget measured against zero rows is vacuous"
    assert "P75B1/MECH" not in names


def test_section_published_counts_runs_four_queries():
    assert count_queries(views_ui._section_published_counts) <= 4
