"""bench_alert normalises by the median case so a uniformly slow runner is not a regression."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "bench_alert", Path(__file__).resolve().parents[1] / "scripts" / "bench_alert.py"
)
bench_alert = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench_alert)

BASE = [("a", "baseline", 0.05, 0.0), ("b", "baseline", 2.0, 0.0), ("c", "baseline", 0.01, 0.0), ("d", "baseline", 0.5, 0.0)]


def _run(factors):
    rows = [(c, s, p, p * f) for (c, s, p, _), f in zip(BASE, factors)]
    return bench_alert.find_regressions(rows, threshold=100)


def test_uniform_runner_slowdown_is_not_a_regression():
    assert _run([1.8, 1.7, 1.6, 1.8]) == []  # 2026-10-17 shape: all cases +60-80%


def test_one_case_slower_than_its_peers_is_flagged():
    assert [r[0] for r in _run([1.1, 4.0, 1.0, 1.1])] == ["b"]


def test_whole_suite_slowdown_past_backstop_is_flagged():
    assert len(_run([3.5, 3.5, 3.5, 3.5])) == 4
