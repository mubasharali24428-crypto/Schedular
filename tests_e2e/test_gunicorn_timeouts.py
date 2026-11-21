"""An in-flight publish gets gunicorn's whole drain window before anything SIGKILLs it.

Publish re-solves the whole DB (333s at 900 sessions, docs/capacity_sizing.md). Under the gthread
class `--timeout` does not bound a solve; `--graceful-timeout` does, but only if docker's stop
timeout (10s by default) is longer than it.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _graceful() -> int:
    m = re.search(r'"--graceful-timeout",\s*"(\d+)"', (ROOT / "Dockerfile").read_text())
    assert m, "Dockerfile CMD lost --graceful-timeout"
    return int(m.group(1))


def _stop_grace() -> int:
    m = re.search(r"^\s*stop_grace_period:\s*(\d+)s\s*$", (ROOT / "docker-compose.yml").read_text(), re.M)
    assert m, "docker-compose.yml needs `stop_grace_period: <N>s` (default 10s SIGKILLs a publish)"
    return int(m.group(1))


def test_compose_waits_longer_than_gunicorn_drains():
    assert _stop_grace() > _graceful()


def test_drain_window_covers_the_largest_measured_publish():
    assert _graceful() >= 333  # 900-session whole-DB solve, one run on the dev box
