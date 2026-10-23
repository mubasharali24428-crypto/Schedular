"""bench_alert judges each case against the median case, so a slow runner is not a regression."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "bench_alert", Path(__file__).resolve().parents[1] / "scripts" / "bench_alert.py"
)
bench_alert = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bench_alert)

BASELINE = {
    "gen-small-41": 0.058,
    "gen-medium-41": 2.259,
    "sample-pilot-week": 0.009,
    "sample-mock-lab-windows": 0.004,
    "sample-change-request": 0.005,
    "sample-cse-dept": 0.118,
}
# Two real GitHub Actions runs (artifact bench-latest). 39030121128: runner 1.68x the baseline.
# 38705395177: the worst per-case deviation seen over 10 real runs (+11.3% vs the median case).
REAL_SLOW_RUNNER = [0.098, 3.978, 0.015, 0.006, 0.008, 0.212]
REAL_WORST_DEVIATION = [0.075, 3.087, 0.011, 0.005, 0.006, 0.167]


def _run(tmp_path, monkeypatch, capsys, walls):
    (tmp_path / "baseline.json").write_text(json.dumps([{"case": c, "wall_s": w} for c, w in BASELINE.items()]))
    (tmp_path / "latest.json").write_text(json.dumps([{"case": c, "wall_s": w} for c, w in zip(BASELINE, walls)]))
    monkeypatch.setattr(bench_alert, "BASELINE", tmp_path / "baseline.json")
    monkeypatch.setattr(bench_alert, "LATEST", tmp_path / "latest.json")
    monkeypatch.setattr(sys, "argv", ["bench_alert.py", "--baseline"])
    code = bench_alert.main()
    return code, capsys.readouterr().out


@pytest.mark.parametrize("walls", [REAL_SLOW_RUNNER, REAL_WORST_DEVIATION])
def test_real_ci_runs_pass(tmp_path, monkeypatch, capsys, walls):
    code, out = _run(tmp_path, monkeypatch, capsys, walls)
    assert code == 0, out
    assert "median case" in out


def test_uniform_runner_slowdown_is_not_a_regression(tmp_path, monkeypatch, capsys):
    code, out = _run(tmp_path, monkeypatch, capsys, [w * 1.8 for w in BASELINE.values()])  # 2026-10-17 shape
    assert code == 0, out


def test_one_case_slower_than_its_peers_is_flagged(tmp_path, monkeypatch, capsys):
    walls = [w * 1.25 for w in BASELINE.values()]
    walls[1] *= 2  # gen-medium-41 twice as slow as its peers
    code, out = _run(tmp_path, monkeypatch, capsys, walls)
    assert code == 2
    assert "PERFORMANCE REGRESSION" in out and "gen-medium-41" in out
    assert "WHOLE-SUITE" not in out


def test_millisecond_jitter_on_a_tiny_case_is_not_a_regression(tmp_path, monkeypatch, capsys):
    walls = [w * 1.25 for w in BASELINE.values()]
    walls[3] = 0.009  # 4 ms case reads 9 ms: +80% vs peers, but only ~4 ms in absolute terms
    code, out = _run(tmp_path, monkeypatch, capsys, walls)
    assert code == 0, out


def test_whole_suite_slowdown_past_backstop_says_so(tmp_path, monkeypatch, capsys):
    code, out = _run(tmp_path, monkeypatch, capsys, [w * 3.5 for w in BASELINE.values()])
    assert code == 2
    assert "WHOLE-SUITE SLOWDOWN" in out and "3.50x" in out
    assert "refresh wall_s in bench/baseline.json" in out
