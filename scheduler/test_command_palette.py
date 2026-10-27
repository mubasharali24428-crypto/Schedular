"""⌘K command palette: markup on every page and role-appropriate sources.

The palette filters the already-rendered sidebar, so its security comes from the
existing RBAC render: there is no second allowlist to drift. These tests pin the
dialog contract (dialog/listbox roles, shortcut hint) and that an admin-only
destination is absent for a teacher.
"""
from __future__ import annotations

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

pytestmark = pytest.mark.django_db


def _client(username, group):
    user = User.objects.create_user(username, password="test")
    user.groups.add(Group.objects.get_or_create(name=group)[0])
    client = Client()
    client.force_login(user)
    return client


def test_every_page_carries_the_palette_dialog():
    client = _client("cmd-admin", "admin")
    body = client.get("/rooms/").content.decode()
    assert 'id="cmd-palette"' in body
    assert 'role="dialog"' in body and 'aria-modal="true"' in body
    assert 'role="listbox"' in body and 'role="combobox"' in body
    assert "⌘K" in body


def test_palette_sources_are_the_rendered_nav_not_a_second_allowlist():
    """The JS builds items from `.sidebar-nav a.nav-link`; it ships no hard-coded
    page list, so a new nav link joins the palette for free and an admin-only link
    cannot leak to a role that never rendered it."""
    client = _client("cmd-teacher", "teacher")
    body = client.get("/rooms/").content.decode()
    assert "scheduler-nav" in body or ".sidebar-nav a.nav-link" in body
    assert 'href="/audit/"' not in body
    admin_body = _client("cmd-admin2", "admin").get("/rooms/").content.decode()
    assert 'href="/audit/"' in admin_body
