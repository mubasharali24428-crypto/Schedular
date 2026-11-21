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


def test_both_test_jobs_migrate_the_configured_db_before_the_suites():
    """Subprocess-based tests (the pilot dry-run script, backup drills) shell
    out to `manage.py` against the CONFIGURED database — pytest-django's
    `:memory:` test DB never reaches them. The SQLite job ran with no migrate
    step until 2026-11-21: a fresh checkout has no migrated db.sqlite3 and
    test_pilot_dry_run_script failed with "no such table: scheduler_room" on
    CI only (run 44887080856, table-probe artifact: tables=0 from test #1)."""
    for name in ("test", "test-postgres"):
        assert any("manage.py migrate --noinput" in line for line in _jobs()[name]), name


def test_the_sqlite_job_also_seeds_the_configured_db_for_the_drills():
    """The live_db drills assert a SEEDED configured DB (test_backup_restore_parity:
    "no published version in backup" once migrate landed on CI without a seed —
    run 44889386572). A real dev checkout is migrated AND seeded; CI must mirror
    that or the drills must skip — running them against an empty DB is a lie."""
    lines = _jobs()["test"]
    migrate = next((i for i, line in enumerate(lines)
                    if "manage.py migrate --noinput" in line), None)
    assert migrate is not None, "sqlite job has no migrate step"
    assert any("manage.py seed_mock" in line for line in lines[migrate:migrate + 5]), \
        "sqlite job does not seed right after migrating"


# --- the slow matrix is actually run (P-gap-1, 2026-10-30) ------------------------------------
# History: both test jobs used one expression to pick the marker —
#     ${{ github.event_name == 'schedule' && '' || '-m "not slow"' }}
# On a schedule run the `&&` branch yields the EMPTY STRING, which is falsy, so the `||` fallback
# won and `-m "not slow"` was appended anyway. Verified in the nightly log of run 41032874179:
# the rendered command ends `-m "not slow" --cov=...`. No CI run in history ever deselected 0, so
# the 100 `slow` solver tests (matrix expansion, dual-engine, goldens, properties, profiling)
# have never executed in CI — while five test files' comments claim "CI nightly runs everything".
# The fix drops the expression for two explicit steps gated by `if:`, so the marker is a literal
# argument of the step that means it.

def _pytest_steps() -> list[dict]:
    """Every `- name:` / `if:` / `run:` step that invokes the whole-suite pytest command.

    Line-scoped on purpose: the file is read as text because PyYAML is not a declared dependency
    (see the module docstring), so this walks 6-space-indented step keys instead of parsing YAML.
    The bench job's single-file run is excluded — it selects nothing, so counting it would let a
    job that never runs the matrix read as if it did. Whole-suite steps are recognised by the
    `--ignore` of that one bench file, which is what separates them from the bench job's run.
    """
    marker = "--ignore=tests_e2e/test_bench_harness.py"
    steps: list[dict] = []
    current: dict | None = None
    for line in CI.splitlines():
        if re.match(r"^      - name: ", line):
            if current and marker in current.get("run", ""):
                steps.append(current)
            current = {"name": line.split("- name: ", 1)[1].strip()}
        elif current is not None:
            stripped = line.strip()
            if stripped.startswith("if:"):
                current["if"] = stripped.split("if:", 1)[1].strip()
            elif stripped.startswith("run:"):
                current["run"] = stripped.split("run:", 1)[1].strip()
    if current and marker in current.get("run", ""):
        steps.append(current)
    return steps


def test_some_pytest_step_runs_the_slow_matrix():
    """At least one whole-suite step must run pytest WITHOUT deselecting `slow`."""
    assert any('-m "not slow"' not in s["run"] for s in _pytest_steps()), \
        "every pytest step excludes the slow matrix — CI never runs it"


def test_the_full_suite_step_is_gated_to_nightly_or_an_explicit_opt_in():
    full = [s for s in _pytest_steps() if '-m "not slow"' not in s["run"]]
    assert full, "no full-suite pytest step exists"
    for s in full:
        cond = s.get("if", "")
        assert "== 'schedule'" in cond, f"{s['name']}: nightly is not one of its triggers: {cond!r}"
        assert "full_suite == true" in cond, f"{s['name']}: no opt-in path: {cond!r}"


def test_push_and_pull_request_runs_still_exclude_the_slow_matrix():
    """Each whole-suite step pair is exactly one fast step + one gated full step, so a push cannot
    run the matrix and cannot run nothing. Ordering matters: an ungated fast step would double-run
    alongside the nightly full step."""
    fast = [s for s in _pytest_steps() if '-m "not slow"' in s["run"]]
    full = [s for s in _pytest_steps() if '-m "not slow"' not in s["run"]]
    assert len(fast) == len(full) == 2, f"expected one fast + one full step per test job, got {fast=}, {full=}"
    for s in fast:
        cond = s.get("if", "")
        assert "!= 'schedule'" in cond and "full_suite != true" in cond, \
            f"{s['name']}: not mutually exclusive with the full-suite step: {cond!r}"


def test_no_workflow_expression_relies_on_a_falsy_empty_string_fallback():
    # `cond && '' || fallback` always takes the fallback: '' is falsy in the Actions expression
    # language. Any `&& '' ||` in a live step is the bug this file exists to keep out. Comments are
    # excluded — this file documents the old expression, and a comment cannot break a run.
    live = "\n".join(
        line for line in CI.splitlines() if not line.strip().startswith("#")
    )
    assert "&& '' ||" not in live and '&& "" ||' not in live


def test_the_full_suite_opt_in_is_a_declared_boolean_input():
    head = CI.split("\njobs:\n", 1)[0]
    dispatch = head.split("workflow_dispatch:", 1)[1].split("\n  schedule:")[0]
    assert re.search(r"^\s+inputs:\s*$", dispatch, re.M), \
        "workflow_dispatch declares no inputs, so the slow matrix cannot be run on a branch"
    assert re.search(r"^\s+full_suite:\s*$", dispatch, re.M), "no full_suite input"
    assert re.search(r"^\s+type:\s+boolean\s*$", dispatch, re.M), "full_suite is not a boolean"


def test_nightly_cannot_prove_a_feature_branch_so_the_runbook_shows_the_opt_in():
    """A `schedule` event always checks out the default branch (`main`), so a nightly green is not
    branch coverage. The documented way to prove a branch's slow matrix is the dispatch opt-in."""
    head = CI.split("\njobs:\n", 1)[0]
    assert "schedule:" in head
    runbook = (Path(__file__).resolve().parent.parent / "docs" / "runbook.md").read_text()
    assert "full_suite=true" in runbook, "runbook must document how to run the slow matrix on a branch"
