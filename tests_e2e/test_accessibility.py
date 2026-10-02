"""A5 P82 — accessibility pins: every visible field labelled, skip link present.

Covers the P82 fixes (aria-labels on sibling-label inputs, skip link + target).
Contrast ratios stay a human check (needs a real browser at pilot).
"""

from __future__ import annotations

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import pytest  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.test import Client  # noqa: E402
from html.parser import HTMLParser  # noqa: E402


@pytest.fixture()
def admin_client():
    client = Client()
    User.objects.filter(username="a11y-admin").delete()
    user = User.objects.create_superuser("a11y-admin", password="A11y-Admin-2026!")
    client.force_login(user)
    yield client
    client.logout()
    User.objects.filter(username="a11y-admin").delete()


class LabelParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.label_fors = set()
        self.wrapped = []
        self.in_label = 0
        self.fields = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "label":
            self.in_label += 1
            if "for" in attrs:
                self.label_fors.add(attrs["for"])
        if tag in ("input", "select", "textarea"):
            if attrs.get("type") == "hidden":
                return
            self.fields.append({
                "tag": tag,
                "id": attrs.get("id"),
                "aria": attrs.get("aria-label"),
                "wrapped": self.in_label > 0,
            })

    def handle_endtag(self, tag):
        if tag == "label":
            self.in_label -= 1


def unlabelled(html):
    parser = LabelParser()
    parser.feed(html)
    return [
        f for f in parser.fields
        if not (f["wrapped"] or f["aria"] or (f["id"] and f["id"] in parser.label_fors))
    ]


def test_html_lang_and_skip_link(admin_client):
    html = admin_client.get("/sessions/").content.decode()
    assert '<html lang="en">' in html
    assert 'href="#main-content"' in html
    assert 'id="main-content"' in html


def test_form_pages_have_no_unlabelled_fields(admin_client):
    for page in ("/sessions/", "/rooms/", "/windows/", "/sections/",
                 "/reschedule/", "/import/", "/requests/new/", "/notifications/"):
        response = admin_client.get(page)
        assert response.status_code == 200, page
        missing = unlabelled(response.content.decode())
        assert missing == [], (page, missing)


def test_login_fields_labelled():
    client = Client()
    missing = unlabelled(client.get("/accounts/login/").content.decode())
    assert missing == [], missing
