"""P76 — cache trigger pin: fails the day a page gets slow enough to need a cache.

Threshold (docs/cache_trigger.md): /publish/ p95 > 500ms over 20 in-process
Client samples. Measured 2026-10-02: p95 3.35ms. If this test ever goes red,
the trigger has fired — build the cache_page plan in the trigger doc.
"""
from __future__ import annotations

import os
import time

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import pytest  # noqa: E402
from django.test import Client  # noqa: E402


@pytest.fixture()
def client():
    return Client()

TRIGGER_P95_MS = 500.0
SAMPLES = 20


def p95_ms(client, path):
    samples = []
    for _ in range(SAMPLES):
        start = time.perf_counter()
        response = client.get(path)
        assert response.status_code == 200, f"{path} -> {response.status_code}"
        samples.append((time.perf_counter() - start) * 1000)
    samples.sort()
    return samples[int(0.95 * len(samples)) - 1]


def test_publish_p95_below_cache_trigger(client):
    measured = p95_ms(client, "/publish/")
    assert measured < TRIGGER_P95_MS, f"cache trigger FIRED: /publish/ p95={measured:.1f}ms"


def test_export_csv_p95_below_cache_trigger(client):
    measured = p95_ms(client, "/export/csv/")
    assert measured < TRIGGER_P95_MS, f"cache trigger FIRED: /export/csv/ p95={measured:.1f}ms"
