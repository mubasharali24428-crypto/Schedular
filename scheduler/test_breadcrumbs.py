"""Breadcrumb context processor + rendering."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from django.contrib.auth.models import User
from django.test import Client

from scheduler.context_processors import breadcrumbs

pytestmark = pytest.mark.django_db


def test_dashboard_has_no_breadcrumbs():
    assert breadcrumbs(SimpleNamespace(path="/"))["breadcrumbs"] == []


def test_nested_path_builds_a_trail():
    crumbs = breadcrumbs(SimpleNamespace(path="/settings/people/"))["breadcrumbs"]
    assert [c["label"] for c in crumbs] == ["Dashboard", "Settings", "People & roles"]
    assert crumbs[0]["url"] == "/"
    assert crumbs[-1]["url"] == "/settings/people/"


def test_unknown_segment_is_title_cased():
    crumbs = breadcrumbs(SimpleNamespace(path="/rooms/R1/"))["breadcrumbs"]
    assert crumbs[-1]["label"] == "R1"


def test_page_renders_the_breadcrumb_nav():
    admin = User.objects.create_superuser("crumb-admin", password="test")
    client = Client()
    client.force_login(admin)
    body = client.get("/rooms/").content.decode()
    assert 'class="breadcrumbs"' in body
    assert "Dashboard" in body and "Rooms" in body


def test_dashboard_omits_the_nav():
    admin = User.objects.create_superuser("crumb-admin2", password="test")
    client = Client()
    client.force_login(admin)
    assert 'aria-label="Breadcrumb"' not in client.get("/").content.decode()
