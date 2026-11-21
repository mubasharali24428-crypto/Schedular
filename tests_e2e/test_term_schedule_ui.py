"""E2E: the /schedule/ term page — route, report rendering, conflict rendering.

The engine itself is pinned in scheduler/test_recurrence.py and
scheduler/test_fall2026_fixture.py; these tests prove the page wires the DB
through that engine to a human: the empty state points at the seed command, the
main dataset renders clean, and the conflict dataset renders exactly the three
conflict kinds plus the capacity warning.
"""
from __future__ import annotations

import pytest
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

pytestmark = pytest.mark.django_db


@pytest.fixture()
def client():
    return Client()


def test_empty_state_points_at_the_seed_command(client):
    r = client.get(reverse("ui:term_schedule"))
    assert r.status_code == 200
    body = r.content.decode()
    assert "No terms seeded" in body
    assert "seed_fall_2026" in body


def test_main_dataset_renders_the_clean_report(client):
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    r = client.get(reverse("ui:term_schedule"))
    assert r.status_code == 200
    body = r.content.decode()
    assert "Fall 2026" in body
    assert "CS-101 Introduction to Programming" in body
    assert "Science Building 101" in body          # room display name, not the code
    assert "Jordan Lee" in body
    assert "Thanksgiving Break" in body            # closure row
    assert ">144 (1 cancelled, 1 moved)<" in body  # occurrence totals under the dl
    assert body.count("badge-conflict") == 2       # the closure badge + the cancelled badge
    assert "Side A" not in body                    # no conflict table on a clean dataset
    table = body.split('id="term-occurrences"')[1]
    # The table is paged (M-4): 100 occurrences + the header row, with the pager
    # naming the full 144. The total above is the completeness assertion.
    assert table.count("<tr") == 101
    assert "144 rows" in table
    assert "cancelled" in table and "moved" in table


def test_export_csv_downloads_the_dated_occurrences(client):
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    r = client.get(reverse("ui:term_export_csv"))
    assert r.status_code == 200
    assert r["Content-Type"].startswith("text/csv")
    assert r["Content-Disposition"] == 'attachment; filename="term-fall-2026.csv"'
    lines = r.content.decode().splitlines()
    assert lines[0] == "date,weekday,start,end,course,teacher,room,status"
    assert len(lines) == 1 + 144
    assert sum(1 for line in lines if line.endswith(",cancelled")) == 1
    assert sum(1 for line in lines if line.endswith(",moved")) == 1


def test_export_ics_downloads_the_calendar(client):
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    r = client.get(reverse("ui:term_export_ics"))
    assert r.status_code == 200
    assert r["Content-Type"].startswith("text/calendar")
    assert r["Content-Disposition"] == 'attachment; filename="term-fall-2026.ics"'
    body = r.content.decode()
    assert body.count("BEGIN:VEVENT") == 144
    assert "STATUS:CANCELLED" in body


def test_exports_404_when_no_terms_exist(client):
    assert client.get(reverse("ui:term_export_csv")).status_code == 404
    assert client.get(reverse("ui:term_export_ics")).status_code == 404


def test_schedule_page_offers_the_downloads(client):
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    body = client.get(reverse("ui:term_schedule")).content.decode()
    assert "/schedule/export.csv?term=fall-2026" in body
    assert "/schedule/export.ics?term=fall-2026" in body


def test_conflict_dataset_renders_all_three_kinds_plus_capacity(client):
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    call_command("seed_fall_2026", "--dataset", "conflict", "--allow-production", verbosity=0)
    r = client.get(reverse("ui:term_schedule"), {"term": "fall-2026-conflict"})
    assert r.status_code == 200
    body = r.content.decode()
    assert "Fall 2026 (Conflict Lab)" in body
    assert body.count("badge-conflict") >= 3        # room + instructor + student rows
    assert "Science Building 101" in body
    assert "Jordan Lee" in body
    assert "ERP-2026-1001" in body                  # student conflict names the student
    assert "66 enrolled &gt; 60 seats" in body      # the one capacity warning


def test_term_selector_offers_both_terms(client):
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    call_command("seed_fall_2026", "--dataset", "conflict", "--allow-production", verbosity=0)
    body = client.get(reverse("ui:term_schedule")).content.decode()
    assert 'id="term-select"' in body
    assert "Fall 2026 (Conflict Lab)" in body


def test_unknown_term_falls_back_to_first(client):
    call_command("seed_fall_2026", "--allow-production", verbosity=0)
    r = client.get(reverse("ui:term_schedule"), {"term": "does-not-exist"})
    assert r.status_code == 200
    assert "Fall 2026" in r.content.decode()


def test_nav_link_is_reachable_from_the_dashboard(client):
    body = client.get(reverse("ui:dashboard")).content.decode()
    assert reverse("ui:term_schedule") in body
