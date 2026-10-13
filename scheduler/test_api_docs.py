"""A1 P93 — API docs pins: schema + browser docs are served."""
from __future__ import annotations

import json

from django.test import Client

client = Client()


def test_openapi_schema_served_with_both_paths():
    response = client.get("/api/openapi.json")
    assert response.status_code == 200
    paths = json.loads(response.content)["paths"]
    assert "/api/v1/versions" in paths
    assert "/api/v1/versions/{semester}/{department}/assignments" in paths


def test_swagger_browser_served():
    assert client.get("/api/docs").status_code == 200
