"""Batch 2 — pins scripts/pilot_dry_run.sh and fixtures/pilot_rehearsal/."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "pilot_dry_run.sh"
ROOMS = REPO / "fixtures" / "pilot_rehearsal" / "rooms.csv"
SESSIONS = REPO / "fixtures" / "pilot_rehearsal" / "sessions.csv"

pytestmark = pytest.mark.skipif(
    not os.access(SCRIPT, os.X_OK), reason="pilot_dry_run.sh not executable"
)


def test_bundled_pilot_fixtures_exist():
    assert ROOMS.is_file() and SESSIONS.is_file()


def test_pilot_dry_run_script_exits_zero():
    env = dict(os.environ)
    env.pop("DJANGO_SETTINGS_MODULE", None)
    proc = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "0 rejected" in proc.stdout
    assert "shadow compare module OK" in proc.stdout

@pytest.mark.parametrize("bad_rows", [1, 10])
def test_pilot_dry_run_fails_on_any_rejected_row(tmp_path, bad_rows):
    """Negative control: `10 rejected` once matched an unanchored `0 rejected` grep."""
    rooms = tmp_path / "rooms.csv"
    header = ROOMS.read_text().splitlines()[0]
    rooms.write_text("\n".join([header] + [f"BAD{i},,notanumber,theory,CSE," for i in range(bad_rows)]) + "\n")
    env = dict(os.environ)
    env.pop("DJANGO_SETTINGS_MODULE", None)
    proc = subprocess.run(["bash", str(SCRIPT), str(rooms), str(SESSIONS)], cwd=REPO,
                          capture_output=True, text=True, timeout=120, env=env)
    assert f"{bad_rows} rejected of {bad_rows} rows" in proc.stdout
    assert proc.returncode != 0, proc.stdout
    assert "PASS" not in proc.stdout
