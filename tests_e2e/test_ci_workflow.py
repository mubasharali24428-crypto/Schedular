"""R2.3 -- the CI gates can actually gate: every job installs the lock, and no gate step ends in
a `|| echo` fallback that swallows its failure.

Reads ci.yml as text (comments stripped, split per job): PyYAML is not a declared dependency and CI
installs the lock only, so importing it here broke collection on the first real CI run.
"""
import re
from pathlib import Path

CI = (Path(__file__).resolve().parent.parent / ".github/workflows/ci.yml").read_text()


def _jobs() -> dict[str, list[str]]:
    """job name -> its non-comment lines (a job header is a 2-space-indented `name:` under `jobs:`)."""
    body = CI.split("\njobs:\n", 1)[1]
    jobs: dict[str, list[str]] = {}
    current = None
    for line in body.splitlines():
        header = re.match(r"^  ([\w-]+):\s*$", line)
        if header:
            current = jobs.setdefault(header.group(1), [])
        elif current is not None:
            code = line.split(" #", 1)[0].rstrip()
            if code.strip() and not code.lstrip().startswith("#"):
                current.append(code)
    return jobs


def _lines():
    for name, lines in _jobs().items():
        for line in lines:
            yield name, line


def test_every_job_that_installs_dependencies_installs_the_lock():
    for name, lines in _jobs().items():
        installs = [line for line in lines if "pip install" in line]
        if installs:
            assert any("-r requirements-lock.txt" in line for line in installs), name
            assert not any("-r requirements.txt" in line for line in installs), name


def test_no_step_swallows_its_own_failure():
    for name, line in _lines():
        assert "|| echo" not in line and "|| true" not in line, f"{name}: {line!r}"


def test_bench_step_compares_against_the_committed_baseline():
    runs = [line for _, line in _lines() if "bench_alert.py" in line]
    assert runs and all("--baseline" in line for line in runs)
    # 50 is relative to the MEDIAN case (scripts/bench_alert.py), not the baseline: the absolute 50
    # false-positived on 2026-10-17 (uniform +60-80% runner slowdown, run 39027845407). Over 10 real
    # runs the worst case was +11.3% vs its peers, so 50 has ~4x headroom. Tests: test_bench_alert.py.
    assert all("--threshold=50" in line for line in runs)


def test_the_parser_sees_all_three_jobs():
    assert set(_jobs()) == {"test", "test-postgres", "bench"}
