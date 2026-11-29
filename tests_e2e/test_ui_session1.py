"""UI session 1 pins: what a person sees after the Session-1 chunks.

Like test_dom_smoke, these read rendered HTML through the test Client; a
real-browser pass stays a human action (Playwright is declined in-repo).
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from scheduler.models_version import AppUser

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded(db):
    call_command("seed_mock", verbosity=0)


@pytest.fixture()
def admin(db):
    User.objects.filter(username="s1-admin").delete()
    user = User.objects.create_superuser("s1-admin", password="S1-Admin-2026!")
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture()
def hod(db):
    group, _ = Group.objects.get_or_create(name="hod")
    User.objects.filter(username="s1-hod").delete()
    user = User.objects.create_user("s1-hod", password="S1-Hod-2026!")
    user.groups.add(group)
    AppUser.objects.create(user=user, name="s1-hod", role="hod", department="CSE")
    client = Client()
    client.force_login(user)
    return client


@pytest.fixture()
def teacher(db):
    User.objects.filter(username="s1-teacher").delete()
    user = User.objects.create_user("s1-teacher", password="S1-Teacher-2026!")
    client = Client()
    client.force_login(user)
    return client


# --- chunk 2: one mock-data warning ------------------------------------------

def test_one_dismissible_mock_strip_replaces_the_scattered_badges(admin):
    html = admin.get("/").content.decode()
    assert html.count('id="mock-strip"') == 1
    assert 'id="mock-dismiss"' in html and 'aria-label="Dismiss mock-data notice"' in html
    strip = html[html.index('id="mock-strip"'):]
    strip = strip[:strip.index("</div>")]
    assert "MOCK" in strip and "not official" in strip and "before publishing" in strip
    # The sidebar brand block and the dashboard welcome no longer carry their own badge.
    brand = html[html.index('<div class="sidebar-brand">'):html.index('<nav class="sidebar-nav"')]
    assert "MOCK" not in brand
    assert "workspace-notice" not in html


def test_mock_dismissal_is_per_session_not_persistent(admin):
    html = admin.get("/").content.decode()
    assert "sessionStorage.setItem('scheduler-mock-dismissed'" in html
    assert "sessionStorage.getItem('scheduler-mock-dismissed')" in html
    assert "localStorage.setItem('scheduler-mock-dismissed'" not in html


# --- chunk 3: dashboard leads with the numbers --------------------------------

def test_published_dashboard_puts_the_five_counts_before_the_week(admin):
    response = admin.get("/")
    html = response.content.decode()
    assert "A little clarity" not in html
    assert "Upcoming Sessions" not in html
    for needle in ("Week at a glance", "wg-block", "Room use", "heat-fill", 'id="sessions-list"'):
        assert needle in html, needle
    # Counts first: before the Today card and before the week grid.
    assert html.index('id="kpi-requests"') < html.index("Week at a glance")
    assert html.index('id="kpi-sections"') < html.index('id="today-heading"')
    assert reverse("ui:requests") in html
    # The pending-requests card is the link, and the number keeps its id.
    card = html[:html.index('id="kpi-requests"')]
    card = card[card.rindex("<a "):]
    assert f'href="{reverse("ui:requests")}"' in card


def test_pending_requests_turn_loud_only_when_someone_is_waiting(admin):
    response = admin.get("/")
    html = response.content.decode()
    waiting = response.context["kpi"]["requests"]
    assert (waiting > 0) == ("stat-card--attention" in html)


def test_unpublished_dashboard_keeps_a_short_welcome_with_one_next_action(teacher):
    from scheduler.models_version import TimetableVersion

    TimetableVersion.objects.filter(state="published").update(state="archived")
    html = teacher.get("/").content.decode()
    assert "A little clarity" not in html
    assert "Nothing is published yet." in html
    for kpi in ("kpi-sections", "kpi-rooms", "kpi-sessions", "kpi-windows", "kpi-requests"):
        assert f'id="{kpi}"' in html
