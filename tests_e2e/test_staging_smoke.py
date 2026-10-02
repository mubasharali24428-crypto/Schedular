"""A5 P64 — staging smoke: the prod-like profile serves + gates.

Per-test override only (dev default gate-off untouched): DEBUG=False,
testserver host, login gate on. No token configured, so the API must
fail closed. Needs Django installed (`pip install -r requirements.txt`).
"""
from __future__ import annotations

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import pytest  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.test import Client, override_settings  # noqa: E402
from django.urls import reverse  # noqa: E402

PRODLIKE = override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"], SCHED_REQUIRE_LOGIN=True)


@pytest.fixture()
def client():
    return Client()


@pytest.fixture()
def authed_client(client):
    # P69 exempted /healthz/+/readyz/ from the session gate (orchestrators probe
    # anonymously); authed session retained — still a valid caller, harmless.
    User.objects.filter(username="staging-smoke").delete()
    user = User.objects.create_user("staging-smoke", password="Staging-Smoke-2026!")
    client.force_login(user)
    yield client
    client.logout()
    User.objects.filter(username="staging-smoke").delete()


@PRODLIKE
def test_healthz_200_under_prod_profile(authed_client):
    response = authed_client.get("/healthz/")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@PRODLIKE
def test_readyz_200_under_prod_profile(authed_client):
    response = authed_client.get("/readyz/")
    assert response.status_code == 200
    assert response.json()["database"] == "ok"  # P69 shape (was True)


@PRODLIKE
def test_probes_answer_anonymously_under_prod_profile(client):
    # P69: orchestrators probe with no session — gate must not 302 them.
    assert client.get("/healthz/").status_code == 200
    assert client.get("/readyz/").status_code == 200


@PRODLIKE
def test_login_page_renders_under_prod_profile(client):
    response = client.get(reverse("login"))
    assert response.status_code == 200
    assert "Sign In" in response.content.decode()


@PRODLIKE
def test_anonymous_publish_redirects_to_login(client):
    response = client.get(reverse("ui:publish_page"))
    assert response.status_code == 302
    assert reverse("login") in response["Location"]


@PRODLIKE
def test_api_versions_without_token_is_401(client):
    assert client.get("/api/v1/versions").status_code == 401
