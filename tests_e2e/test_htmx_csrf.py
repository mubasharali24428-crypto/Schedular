"""The base template must hand htmx a *parseable* CSRF header.

Regression: `hx-headers` once held backslash-escaped quotes (invalid JSON), so htmx sent no token and
every htmx POST/DELETE (publish, archive, approve, add/delete rows) returned 403 in a real browser.
Django's default test client skips CSRF checks, which is why nothing else caught it.
"""
import json
import re

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

pytestmark = pytest.mark.django_db


def test_hx_headers_is_valid_json_and_authorises_a_post():
    user = get_user_model().objects.create_superuser("csrf-admin", password="pw-csrf-12345")
    client = Client(enforce_csrf_checks=True)
    client.force_login(user)
    html = client.get("/rooms/").content.decode()

    raw = re.search(r"hx-headers='([^']*)'", html).group(1)
    token = json.loads(raw)["X-CSRFToken"]  # raises if the attribute is not valid JSON
    assert token

    body = {"code": "CSRF1", "capacity": 30, "type": "theory", "home_dept": "CSE"}
    assert client.post("/rooms/", body, HTTP_X_CSRFTOKEN=token).status_code != 403
    assert client.post("/rooms/", body).status_code == 403  # and without the header it is refused
