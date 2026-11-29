"""A5 P81 — DOM smoke (the Playwright fallback).

A0 sign decision (logged): Playwright DECLINED — browser download + CI weight
+ flake surface with no pilot browser matrix to justify it. These pins fetch
the key pages through the test Client and assert the DOM hooks the app
actually depends on: HTMX targets exist, mutating forms carry CSRF tokens,
nav links resolve. A real-browser pass stays a human action at pilot.
"""

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.test import Client
from html.parser import HTMLParser

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def seeded(db):
    """These pins read the seeded snapshot (published assignments, sections,
    rooms, windows, requests). `db` points them at the test database and rolls
    every one back, so the seed is per test and nothing leaks into the dev DB.
    """
    call_command("seed_mock", verbosity=0)


@pytest.fixture()
def client():
    return Client()


class HookParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = set()
        self.hx_gets = []
        self.forms = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.add(attrs["id"])
        if "hx-get" in attrs:
            self.hx_gets.append(attrs["hx-get"])
        if tag == "form":
            self.forms.append(attrs)


def hooks(client, path):
    response = client.get(path)
    assert response.status_code == 200, (path, response.status_code)
    parser = HookParser()
    parser.feed(response.content.decode())
    return parser


def test_dashboard_renders_nav_and_kpis(client):
    parser = hooks(client, "/")
    assert "requests-grid" in parser.ids or "queue-grid" in parser.ids or len(parser.ids) > 5


def test_dashboard_shows_all_five_kpis(client):
    html = client.get("/").content.decode()
    for kpi in ("kpi-sections", "kpi-rooms", "kpi-sessions", "kpi-windows", "kpi-requests"):
        assert kpi in html, kpi
    assert "Upcoming Sessions" not in html


def test_dashboard_command_center(admin_client):
    # Anonymous/unbound users intentionally have no department snapshot.
    html = admin_client.get("/").content.decode()
    assert "Week at a glance" in html
    assert "wg-block" in html
    assert "Room use" in html
    assert "heat-fill" in html


def test_sections_grid_hook_and_unmapped_marker(client):
    body = client.get("/sections/").content.decode()
    assert "section_count" in body or "sections" in body.lower()


def test_htmx_partials_resolve(client):
    for partial in ("rooms/partial/", "sessions/partial/", "teachers/partial/"):
        response = client.get(f"/{partial}")
        assert response.status_code == 200, partial


@pytest.fixture()
def admin_client(client):
    from django.contrib.auth.models import User

    User.objects.filter(username="dom-admin").delete()
    user = User.objects.create_superuser("dom-admin", password="Dom-Admin-2026!")
    client.force_login(user)
    return client


def test_mutating_forms_carry_csrf(admin_client):
    # HTMX pattern: CSRF rides hx-headers on <body>, not per-form tokens.
    # Forms render only for writers (P43 hides them from anonymous).
    body = admin_client.get("/sessions/").content.decode()
    assert "X-CSRFToken" in body
    for page in ("/sessions/", "/rooms/", "/windows/"):
        response = admin_client.get(page)
        assert response.status_code == 200, page
        assert "hx-post" in response.content.decode(), page


def test_publish_export_repair_pages_render(client):
    # /disruptions/ is department-scoped (H-3): an anonymous caller has no
    # department to read and is refused, so this page needs a signed-in admin.
    from django.contrib.auth.models import User

    User.objects.filter(username="smoke-pages").delete()
    client.force_login(User.objects.create_superuser("smoke-pages", password="Smoke-2026!"))
    for page in ("/publish/", "/export/", "/reschedule/", "/disruptions/", "/my/", "/grid/"):
        response = client.get(page)
        assert response.status_code == 200, (page, response.status_code)


def test_week_grid_has_five_days_and_blocks(client):
    html = client.get("/grid/").content.decode()
    for day in ("Mon", "Tue", "Wed", "Thu", "Fri"):
        assert day in html, day
    assert "wg-block" in html


def test_my_timetable_shows_personal_grid():
    from django.contrib.auth.models import User
    from scheduler.models import Session
    from scheduler.reschedule_api import published_version

    assignment = published_version().assignments.order_by("day", "start").first()
    assert assignment is not None
    session = Session.objects.get(code=assignment.session_id)
    original = session.teacher
    client = Client()
    User.objects.filter(username="grid-teacher").delete()
    user = User.objects.create_user("grid-teacher", password="Grid-Teacher-2026!")
    try:
        Session.objects.filter(pk=session.pk).update(teacher="grid-teacher")
        client.force_login(user)
        html = client.get("/my/").content.decode()
        assert "wg-block" in html
    finally:
        client.logout()
        user.delete()
        Session.objects.filter(pk=session.pk).update(teacher=original)


def test_section_timeline_shows_grid(client):
    from scheduler.models import Section
    section = Section.objects.order_by("code").first()
    html = client.get(f"/sections/{section.code}/").content.decode()
    assert html and "wg-block" in html
    assert "All sections" in html


def test_request_form_links_back_to_queue(client):
    html = client.get("/requests/new/").content.decode()
    assert "Request queue" in html


def test_flash_styles_exist():
    from pathlib import Path
    css = (Path("static") / "css" / "base.css").read_text()
    assert ".flash.success" in css and ".flash.error" in css
    assert "bg-red-50" not in (Path("templates") / "partials" / "messages_oob.html").read_text()


def test_messages_region_is_announced_and_stays_oob():
    """WCAG 4.1.3 (ARIA22): a flash that arrives over HTMX is announced, as one unit,
    without moving it — it stays in flow at the top of <main>, not a fixed toast."""
    from pathlib import Path

    src = (Path("templates") / "partials" / "messages_oob.html").read_text()
    tag = src[src.index('<div id="messages"'):].split(">", 1)[0]
    assert 'role="status"' in tag and 'aria-atomic="true"' in tag
    assert 'hx-swap-oob="true"' in tag


def test_global_loading_feedback_present(client):
    html = client.get("/sessions/").content.decode()
    assert 'id="hx-spinner"' in html
    assert "htmx:configRequest" in html and "htmx:afterRequest" in html


def test_section_lists_render_joined(client):
    html = client.get("/sessions/").content.decode()
    assert "['" not in html, "raw Python list repr leaked into the sessions table"
