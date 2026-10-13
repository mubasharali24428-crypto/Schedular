"""R2.3 -- the CI gates can actually gate: every job installs the lock, and no gate step ends in
a `|| echo` fallback that swallows its failure."""
from pathlib import Path

import yaml

WORKFLOW = yaml.safe_load((Path(__file__).resolve().parent.parent / ".github/workflows/ci.yml").read_text())


def _steps():
    for name, job in WORKFLOW["jobs"].items():
        for step in job["steps"]:
            yield name, step.get("run", "")


def test_every_job_that_installs_dependencies_installs_the_lock():
    for name, job in WORKFLOW["jobs"].items():
        installs = [run for job_name, run in _steps() if job_name == name and "pip install" in run]
        if installs:
            assert any("-r requirements-lock.txt" in run for run in installs), name
            assert not any("-r requirements.txt" in run for run in installs), name


def test_no_step_swallows_its_own_failure():
    for name, run in _steps():
        assert "|| echo" not in run and "|| true" not in run, f"{name}: {run!r}"


def test_bench_step_compares_against_the_committed_baseline():
    runs = [run for _, run in _steps() if "bench_alert.py" in run]
    assert runs and all("--baseline" in run for run in runs)
