"""The list grids must page: /sessions/ alone holds 306 seeded rows, /publish/
will hold a full snapshot, and /students/ is next to the enrollment importer.

Paging is only proven by a request that asks for page 2 and gets *different*
rows, and by the dashboard fragment (which has no pager target) staying whole.
"""
from __future__ import annotations

import pytest
from django.urls import reverse

from scheduler.models import Session

ROW_COUNT = 60


@pytest.fixture
def many_sessions(db):
    Session.objects.filter(code__startswith="ZZ-PG-").delete()
    Session.objects.bulk_create([
        Session(code=f"ZZ-PG-{i:03d}", course=f"ZZ Course {i:03d}", duration_min=90,
                section_ids=[f"ZZS{i % 3}"], combined_strength=45, teacher="t-zz-pager",
                required_room_type="theory", dept="CSE")
        for i in range(ROW_COUNT)
    ])
    yield
    Session.objects.filter(code__startswith="ZZ-PG-").delete()


@pytest.fixture
def admin(client, django_user_model):
    user = django_user_model.objects.create_superuser("zz-pager-admin", "a@x.invalid", "pw-1")
    client.force_login(user)
    yield client
    user.delete()


def _rows(html: str) -> int:
    """Rows for the fixture courses — the table shows the course, not the code."""
    return html.count("ZZ Course ")


def test_sessions_page_renders_one_page_not_the_table(admin, many_sessions):
    body = admin.get(reverse("ui:sessions")).content.decode()
    assert _rows(body) == 50
    assert "page 1 of" in body


def test_page_two_shows_the_other_rows(admin, many_sessions):
    first = admin.get(reverse("ui:sessions")).content.decode()
    second = admin.get(reverse("ui:sessions"), {"page": "2"}).content.decode()
    assert _rows(second) == ROW_COUNT - 50
    assert "ZZ Course 050" in second and "ZZ Course 050" not in first


def test_out_of_range_page_clamps_instead_of_500(admin, many_sessions):
    response = admin.get(reverse("ui:sessions"), {"page": "999"})
    assert response.status_code == 200
    assert "page 2 of" in response.content.decode()


def test_sessions_fragment_pages_and_reports_the_full_count(admin, many_sessions):
    """The fragment is an ordinary list surface: 50 rows plus a pager that names
    the whole catalogue. (It used to return all 60 rows / 147 KB because the
    dashboard included it; the dashboard truncates to five rows and links on.)"""
    body = admin.get(reverse("ui:sessions_partial")).content.decode()
    assert _rows(body) == 50
    assert f"{ROW_COUNT} rows" in body
    assert "grid-pager" in body


def test_a_write_response_pages_the_current_query(admin, many_sessions):
    """After a delete the grid must come back scoped to a page, not the table."""
    target = Session.objects.filter(code="ZZ-PG-059").first()
    body = admin.post(reverse("ui:session_delete", args=[target.pk])).content.decode()
    assert _rows(body) == 50
