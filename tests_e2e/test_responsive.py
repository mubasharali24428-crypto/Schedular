"""A5 P83 — responsive round-2 pins: viewport, breakpoints, table scroll.

Touch-target sizes and real-device rendering stay human checks at pilot.
"""

from __future__ import annotations

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import re  # noqa: E402
import pytest  # noqa: E402
from django.test import Client  # noqa: E402
from pathlib import Path  # noqa: E402


@pytest.fixture()
def client():
    return Client()


def test_viewport_meta_present(client):
    html = client.get("/sessions/").content.decode()
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in html


def test_breakpoints_cover_phone_and_tablet():
    css = (Path("static") / "css" / "base.css").read_text()
    for width in ("1023px", "768px", "640px", "375px"):
        assert f"max-width: {width}" in css, width


def test_tables_scroll_instead_of_overflowing(client):
    css = (Path("static") / "css" / "base.css").read_text()
    assert ".table-scroll" in css and "overflow-x: auto" in css
    for page in ("/sessions/", "/rooms/", "/teachers/", "/publish/", "/requests/"):
        html = client.get(page).content.decode()
        assert '<table' in html, page
        tables = len(re.findall(r"<table", html))
        wrappers = len(re.findall(r"table-scroll", html))
        assert wrappers >= tables, (page, tables, wrappers)


def test_bottom_nav_contains_grid_and_scrolls(client):
    html = client.get("/").content.decode()
    assert "mobile-bottom-nav" in html
    assert 'href="/grid/"' in html
    css = (Path("static") / "css" / "base.css").read_text()
    assert re.search(r"\.mobile-bottom-nav \{[^}]*overflow-x: auto", css)
