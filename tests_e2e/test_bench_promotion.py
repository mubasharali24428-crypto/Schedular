"""Council F4 — the engine promotion dashboard: the trailing all-green streak
parsed read-only from the append-only bench JSONL, shown writer-only, with
honest provenance (fixture evidence, heuristic stays default, flip stays an
operator decision).
"""
from __future__ import annotations

import json

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from scheduler import bench_engines

pytestmark = pytest.mark.django_db

PREFIX = "F4-"


def _run(green: bool, at: str = "2026-11-21T00:00:00+00:00") -> str:
    case = {"case": f"{PREFIX}sample", "placed_delta": 0 if green else -1,
            "conflicts_delta": 0, "cpsat_better": green}
    return json.dumps({"generated_at": at, "all_green": green, "cases": [case]})


def _history(tmp_path, lines):
    path = tmp_path / "engine-deltas.jsonl"
    path.write_text("\n".join(lines) + "\n")
    return path


# --- the streak math ------------------------------------------------------------

def test_missing_history_reports_the_command(tmp_path):
    status = bench_engines.promotion_status(history_path=tmp_path / "missing.jsonl")
    assert status == {"runs": 0, "streak": 0, "required": 10, "eligible": False,
                      "last_run": None, "recent": [],
                      "note": "no bench history yet — run manage.py bench_engines"}


def test_streak_counts_only_the_trailing_run(tmp_path):
    path = _history(tmp_path, [_run(True), _run(False), _run(True), _run(True)])
    status = bench_engines.promotion_status(history_path=path)
    assert (status["runs"], status["streak"], status["eligible"]) == (4, 2, False)
    assert [run["all_green"] for run in status["recent"]] == [True, True, False, True]


def test_eligible_at_exactly_the_required_streak(tmp_path):
    path = _history(tmp_path, [_run(True) for _ in range(10)])
    status = bench_engines.promotion_status(history_path=path)
    assert status["streak"] == 10 and status["required"] == 10
    assert status["eligible"] is True


def test_nine_green_is_not_eligible(tmp_path):
    path = _history(tmp_path, [_run(True) for _ in range(9)])
    assert bench_engines.promotion_status(history_path=path)["eligible"] is False


def test_blank_lines_are_skipped(tmp_path):
    path = _history(tmp_path, [_run(True), "", _run(True)])
    assert bench_engines.promotion_status(history_path=path)["streak"] == 2


# --- the page and its gates -----------------------------------------------------

def _writers_client():
    user = User.objects.create_user(f"{PREFIX}admin", password="x")
    user.groups.add(Group.objects.get_or_create(name="admin")[0])
    user.is_staff = True
    user.save()
    client = Client()
    client.force_login(user)
    return client


def test_page_gates_like_the_metrics_page(tmp_path, monkeypatch):
    monkeypatch.setattr(bench_engines, "BENCH_DIR", tmp_path)
    (tmp_path / "engine-deltas.jsonl").write_text(_run(True) + "\n")
    assert Client().get(reverse("ui:bench_promotion")).status_code == 302
    teacher = User.objects.create_user(f"{PREFIX}teacher", password="x")
    client = Client()
    client.force_login(teacher)
    assert client.get(reverse("ui:bench_promotion")).status_code == 403
    response = _writers_client().get(reverse("ui:bench_promotion"))
    assert response.status_code == 200


def test_page_provenance_stays_honest(tmp_path, monkeypatch):
    monkeypatch.setattr(bench_engines, "BENCH_DIR", tmp_path)
    (tmp_path / "engine-deltas.jsonl").write_text(_run(True, "2026-11-21T09:00:00+00:00") + "\n")
    body = _writers_client().get(reverse("ui:bench_promotion")).content.decode()
    assert "heuristic remains the default engine" in body
    assert "MOCK data" in body
    assert "operator" in body  # the flip decision is named as the operator's
    assert "Evidence complete" not in body  # one green run is not a promotion


def test_eligible_page_names_the_operator_decision(tmp_path, monkeypatch):
    monkeypatch.setattr(bench_engines, "BENCH_DIR", tmp_path)
    (tmp_path / "engine-deltas.jsonl").write_text("\n".join(_run(True) for _ in range(10)) + "\n")
    body = _writers_client().get(reverse("ui:bench_promotion")).content.decode()
    assert "Evidence complete" in body
    assert "stays manual" in body
