"""A1 P93 — API docs pins: schema + browser docs are served."""
from __future__ import annotations

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import json  # noqa: E402

from django.test import Client  # noqa: E402

client = Client()


def test_openapi_schema_served_with_both_paths():
    response = client.get("/api/openapi.json")
    assert response.status_code == 200
    paths = json.loads(response.content)["paths"]
    assert "/api/v1/versions" in paths
    assert "/api/v1/versions/{semester}/{department}/assignments" in paths


def test_swagger_browser_served():
    assert client.get("/api/docs").status_code == 200
