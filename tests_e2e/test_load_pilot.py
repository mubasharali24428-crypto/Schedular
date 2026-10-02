"""A5 P73 — pilot-scale load test: 300 mixed GETs through the in-process test
Client against the seeded 3-dept pilot shape (CSE+MECH from seed_mock, ECE
added via ORM in the fixture). No new deps (no locust/k6): Django's own Client,
SQLite, time.perf_counter. The real gate is "no 500s"; p95 < 500ms per route
class is a generous single-box target. Honest limit: the in-process Client skips
network + WSGI — real load waits for staging on a box.
"""
from __future__ import annotations

import math
import os
import time

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

import pytest  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.core.management import call_command  # noqa: E402
from django.test import Client, override_settings  # noqa: E402

from scheduler.models import Room, Session  # noqa: E402
from scheduler.models_section import Section  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402
from scheduler.models_windows import RoomWindow  # noqa: E402

SEMESTER = "2026-ODD"
TOKEN = "pilot-load-token"
# route class -> (path, requests); N = 300 mixed, fixed mix (deterministic)
ROUTE_MIX = (
    ("publish", "/publish/", 80),
    ("export_csv", "/export/csv/", 60),
    ("api_versions", "/api/v1/versions", 60),
    ("my_timetable", "/my/", 60),
    ("healthz", "/healthz/", 40),
)
P95_LIMIT_MS = 500.0
TOTAL_LIMIT_S = 60.0


@pytest.fixture(scope="module")
def pilot_db():
    """seed_mock's CSE+MECH, plus the pilot's third dept (ECE) via direct ORM."""
    call_command("migrate", verbosity=0)
    call_command("seed_mock", verbosity=0)
    Section.objects.get_or_create(code="ECE-A", defaults={"semester": SEMESTER, "department": "ECE"})
    for code, capacity, kind in (("ECE-R1", 60, "theory"), ("ECE-L1", 40, "lab")):
        room, _ = Room.objects.get_or_create(
            code=code, defaults={"erp_id": None, "capacity": capacity, "type": kind, "home_dept": "ECE"})
        RoomWindow.objects.get_or_create(room=room, days=[0, 1, 2, 3, 4], start="11:00", end="14:00",
                                         applies_to="MOCK:freshers")
    for index, (course, duration, teacher, lab) in enumerate(
            (("EC101", 60, "t-ece-1", False), ("EC102", 90, "t-ece-2", False),
             ("EC103", 120, "t-ece-1", True)), start=1):
        Session.objects.get_or_create(
            code=f"ECE-S{index}",
            defaults={"course": course, "duration_min": duration, "is_merged": False,
                      "section_ids": ["ECE-A"], "combined_strength": 50, "teacher": teacher,
                      "required_room_type": "lab" if lab else None,
                      "windows_group": "seniors" if lab else None})
    TimetableVersion.objects.get_or_create(semester=SEMESTER, department="ECE", state="draft")
    Session.objects.filter(code__in=("S1", "S2")).update(teacher="t-cse-1")  # /my/ serves real rows
    yield


@pytest.fixture()
def client():
    return Client()


@pytest.fixture()
def authed_client(client):
    User.objects.filter(username="t-cse-1").delete()
    user = User.objects.create_user("t-cse-1", password="Load-Pilot-2026!")
    client.force_login(user)
    yield client
    client.logout()
    User.objects.filter(username="t-cse-1").delete()


def test_pilot_shape_is_three_departments(pilot_db):
    assert set(Section.objects.values_list("department", flat=True)) == {"CSE", "MECH", "ECE"}
    assert TimetableVersion.objects.filter(state="published").count() == 1  # CSE snapshot
    assert Session.objects.count() >= 6 and Room.objects.count() >= 5


@override_settings(DEBUG=False, SCHED_REQUIRE_LOGIN=True, ALLOWED_HOSTS=["testserver"], SCHED_API_TOKEN=TOKEN)
def test_load_300_mixed_requests_no_500s(pilot_db, authed_client, client):
    token_client = Client()
    samples = {name: [] for name, _, _ in ROUTE_MIX}
    started = time.perf_counter()
    for name, path, count in ROUTE_MIX:
        for _ in range(count):
            if name == "api_versions":
                began = time.perf_counter()
                response = token_client.get(path, HTTP_AUTHORIZATION=f"Bearer {TOKEN}")
            elif name == "healthz":
                began = time.perf_counter()
                response = client.get(path)
            else:
                began = time.perf_counter()
                response = authed_client.get(path)
            samples[name].append((response.status_code, (time.perf_counter() - began) * 1000.0))
    total_s = time.perf_counter() - started

    print("\nroute        n   mean_ms  p95_ms  max_ms  status")
    for name, _, count in ROUTE_MIX:
        latencies = sorted(ms for _, ms in samples[name])
        p95 = latencies[math.ceil(0.95 * count) - 1]
        mean = sum(latencies) / count
        worst = max(status for status, _ in samples[name])
        print(f"{name:<12} {count:>3} {mean:>8.1f} {p95:>7.1f} {latencies[-1]:>7.1f}  {worst}")
        assert worst == 200, f"{name} returned {worst}"
        assert p95 < P95_LIMIT_MS, f"{name} p95 {p95:.1f}ms >= {P95_LIMIT_MS}ms"
    print(f"total wall: {total_s:.2f}s for {sum(c for _, _, c in ROUTE_MIX)} requests")
    assert total_s < TOTAL_LIMIT_S
