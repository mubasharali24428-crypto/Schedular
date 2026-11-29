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


# --- chunk 4: one palette, groups that collapse -------------------------------

def _sidebar(html):
    return html[html.index('<nav class="sidebar-nav"'):html.index("</nav>", html.index('<nav class="sidebar-nav"'))]


def _groups(html):
    import re

    return re.findall(
        r'<details class="nav-group"([^>]*)>\s*<summary class="nav-group-label">([^<]+)</summary>(.*?)</details>',
        _sidebar(html), re.S)


def test_palette_is_the_only_page_search(admin):
    html = admin.get("/").content.decode()
    assert 'id="cmd-palette"' in html
    assert 'id="nav-search"' not in html and "Find a page" not in html and "nav-empty" not in html
    opener = html[html.index('class="nav-link js-cmd-open'):]
    opener = opener[:opener.index("</button>")]
    assert "Jump to a page" in opener and "⌘K" in opener
    assert 'aria-haspopup="dialog"' in opener and 'aria-controls="cmd-palette"' in opener


def test_admin_nav_has_five_groups_and_only_the_current_one_is_open(admin):
    groups = _groups(admin.get(reverse("ui:rooms")).content.decode())
    assert [g[1] for g in groups] == ["Overview", "Resources", "Timetable", "Operations", "Settings"]
    opened = [g[1] for g in groups if " open" in g[0]]
    assert opened == ["Resources"]


def test_timetable_group_leads_with_my_timetable_week_grid_requests(admin):
    body = {g[1]: g[2] for g in _groups(admin.get("/").content.decode())}["Timetable"]
    order = [body.index(label) for label in ("My timetable", "Week grid", "Requests", "Reschedule")]
    assert order == sorted(order)
    for label in ("Skills", "Availability", "Compare"):
        assert body.index("Reschedule") < body.index(label)


def test_group_membership_follows_the_role(admin, hod, teacher):
    admin_groups = {g[1]: g[2] for g in _groups(admin.get("/").content.decode())}
    assert "Audit log" in admin_groups["Operations"] and "Export" in admin_groups["Operations"]

    hod_html = hod.get("/").content.decode()
    assert "Audit log" not in hod_html and "Solver comparison" not in hod_html and "Error log" not in hod_html
    assert "Operations" in [g[1] for g in _groups(hod_html)]

    teacher_html = teacher.get("/").content.decode()
    teacher_groups = {g[1]: g[2] for g in _groups(teacher_html)}
    assert "Operations" not in teacher_groups
    assert "Export" in teacher_groups["Timetable"]          # still reachable, never dropped
    for admin_only in ("Audit log", "Reschedule", "Publish", "Import", "AI keys", "People"):
        assert admin_only not in _sidebar(teacher_html), admin_only


def test_links_in_closed_groups_stay_in_the_dom_for_the_palette(admin):
    html = admin.get("/").content.decode()       # dashboard: every group but Overview is closed
    sidebar = _sidebar(html)
    for href in (reverse("ui:rooms"), reverse("ui:publish_page"), reverse("ui:audit_page")):
        assert f'href="{href}"' in sidebar
    assert ".sidebar-nav a.nav-link" in html     # the palette still scrapes the rendered nav


def test_palette_script_remembers_recents_and_can_switch_theme(admin):
    html = admin.get("/").content.decode()
    for needle in ("scheduler-recent-pages", "scheduler-nav-groups", "Switch theme", "function toggleTheme"):
        assert needle in html, needle
    assert "getElementById('nav-search')" not in html


# --- chunk 5: the phone bar holds five --------------------------------------

def _bottom_bar(html):
    start = html.index('<nav class="mobile-bottom-nav"')
    return html[start:html.index("</nav>", start)]


def _bar_labels(bar):
    import re

    return re.findall(r'<span class="lbl">([^<]+)</span>', bar)


def test_writer_bar_is_dashboard_grid_requests_publish_more(admin):
    bar = _bottom_bar(admin.get("/").content.decode())
    assert _bar_labels(bar) == ["Dashboard", "Grid", "Requests", "Publish", "More"]
    assert reverse("ui:publish_page") in bar and "Export" not in bar and "Sessions" not in bar


def test_teacher_bar_swaps_publish_for_my_week(teacher):
    bar = _bottom_bar(teacher.get("/").content.decode())
    assert _bar_labels(bar) == ["Dashboard", "Grid", "Requests", "My week", "More"]
    assert reverse("ui:my_timetable") in bar and reverse("ui:publish_page") not in bar


def test_more_is_a_button_that_opens_the_existing_drawer_and_grid_survives_anonymous():
    anon = Client().get("/").content.decode()
    bar = _bottom_bar(anon)
    assert 'href="/grid/"' in bar and 'class="mobile-bottom-nav' in anon
    more = bar[bar.index("<button"):bar.index("</button>")]
    assert 'type="button"' in more and "js-sidebar-open" in more and 'aria-label="Open menu"' in more
    assert ">More<" in more
    assert "document.querySelectorAll('.js-sidebar-open')" in anon and "setOpen(true)" in anon
    # The sidebar keeps the destinations the bar dropped.
    assert 'href="/sessions/"' in anon[:anon.index('<nav class="mobile-bottom-nav"')]


# --- chunk 6: quiet delete ---------------------------------------------------

DELETE_PAGES = (
    ("ui:sessions", "Delete session"),
    ("ui:sections", "Delete section"),
    ("ui:rooms", "Delete room"),
    ("ui:windows", "Remove this window"),
)


@pytest.mark.parametrize("url_name,phrase", DELETE_PAGES)
def test_row_delete_buttons_stay_confirmed_and_get_the_quiet_class(admin, url_name, phrase):
    import re

    html = admin.get(reverse(url_name)).content.decode()
    buttons = [b for b in re.findall(r"<button[^>]*>", html, re.S) if "row-delete" in b]
    assert buttons, f"{url_name}: no .row-delete button"
    for button in buttons:
        assert "hx-confirm=" in button and phrase in button
        assert re.search(r"hx-(delete|post)=", button) and "hx-target=" in button and "hx-swap=" in button
        assert "hidden" not in button and "display" not in button


@pytest.mark.parametrize("url_name,phrase", DELETE_PAGES)
def test_teachers_still_get_no_delete_buttons(teacher, url_name, phrase):
    response = teacher.get(reverse(url_name))
    if response.status_code != 200:
        pytest.skip(f"{url_name} is not served to teachers ({response.status_code})")
    assert "row-delete" not in response.content.decode()


def test_quiet_delete_css_is_muted_by_default_and_never_hides_the_button():
    from pathlib import Path

    css = (Path("static") / "css" / "ui-polish.css").read_text()
    rule = css[css.index(".row-delete {"):]
    rest = rule[:rule.index("}")]
    assert "color: var(--text-muted)" in rest and "text-decoration: none" in rest
    for hidden in ("display: none", "visibility: hidden", "width: 0", "height: 0", "opacity: 0"):
        assert hidden not in rest
    hover = css[css.index("tr:hover .row-delete"):]
    hover = hover[:hover.index("}")]
    assert "tr:focus-within .row-delete" in hover and "underline" in hover
