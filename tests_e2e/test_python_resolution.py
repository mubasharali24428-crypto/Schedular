"""Which interpreter the shell entrypoints run on, and what happens when none fits.

The scripts assumed `python` was on PATH. On a box where only `python3` exists — or
where neither has Django installed — `scripts/test_fast.sh` died with
`No module named pytest` and `quickstart.sh` with `python: command not found`: a
confusing failure for the one command the docs tell you to run to prove the project
works. Resolution order is now `SCHED_PYTHON`, then a repo virtualenv, then `python`
(trusted as-is, so nothing changes where it already worked), then `python3` and any
`python3.x` that can actually import Django, and only then a refusal that names the
override.
"""
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
HELPER = REPO / "scripts" / "sched_python.sh"


def _stub(bindir: Path, name: str, *, body: str, executable: bool = True) -> Path:
    path = bindir / name
    path.write_text("#!/bin/sh\n" + body + "\n")
    if executable:
        path.chmod(0o755)
    return path


def _echo_stub(bindir: Path, name: str) -> Path:
    """A stand-in interpreter that reports what it was asked to run."""
    return _stub(bindir, name, body=f'echo "RAN {name} $*"; exit 0')


def _django_ok(bindir: Path, name: str) -> Path:
    """Passes `import django`, and echoes any other invocation."""
    return _stub(bindir, name, body=(
        'for a in "$@"; do case "$a" in *import*django*) echo ok; exit 0;; esac; done\n'
        f'echo "RAN {name} $*"; exit 0'))


def _run(script: str, *, path_dirs: list[Path], sched_python: str | None = None,
         repo: Path = REPO) -> subprocess.CompletedProcess:
    # /bin and /usr/bin stay on PATH so bash, sh and echo resolve; the stub dirs come
    # first so they win any `command -v python*` lookup.
    env = {"PATH": ":".join([*(str(p) for p in path_dirs), "/bin", "/usr/bin"]),
           "HOME": str(repo), "HELPER": str(HELPER)}
    if sched_python:
        env["SCHED_PYTHON"] = sched_python
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                          env=env, cwd=repo, check=False)


def test_the_helper_is_bash_valid_and_ships_with_the_scripts():
    assert HELPER.is_file(), "scripts/sched_python.sh must exist"
    assert subprocess.run(["bash", "-n", str(HELPER)], capture_output=True).returncode == 0


def test_an_explicit_override_is_used_verbatim_without_being_probed(tmp_path):
    """`SCHED_PYTHON` is a claim, not a question: a deployment that sets it means it, and
    probing an interpreter that cannot import django yet is the right one for a command
    would be a new way to fail."""
    _echo_stub(tmp_path, "python")
    override = _stub(tmp_path, "chosen", body='echo "RAN chosen $*"; exit 0')
    result = _run('. "$HELPER"; sched_resolve_python; "$SCHED_PY" manage.py check',
                  path_dirs=[tmp_path], sched_python=str(override), repo=REPO)
    assert "RAN chosen manage.py check" in result.stdout


def test_a_working_python_on_path_is_still_the_one_used(tmp_path):
    """No behaviour change where the old assumption held."""
    _django_ok(tmp_path, "python")
    result = _run('. "$HELPER"; sched_resolve_python; "$SCHED_PY" manage.py check',
                  path_dirs=[tmp_path], repo=REPO)
    assert "RAN python manage.py check" in result.stdout


def test_a_django_less_python_loses_to_a_python3_that_works(tmp_path):
    """The CI runner, not a hypothetical: GitHub's ubuntu image ships /bin/python with no
    packages, so trusting a bare `python` reproduced the exact failure this resolver exists
    to remove. Every candidate is probed, `python` included."""
    _stub(tmp_path, "python", body=(
        'case "$*" in *django*) echo "No module named django" >&2; exit 1;; esac\n'
        'echo "RAN broken python $*"; exit 0'))
    _django_ok(tmp_path, "python3")
    result = _run('. "$HELPER"; sched_resolve_python; echo "CHOSE=$SCHED_PY"; "$SCHED_PY" -m pytest -q',
                  path_dirs=[tmp_path], repo=REPO)
    assert "RAN broken python" not in result.stdout
    assert result.stdout.split("CHOSE=")[1].splitlines()[0].endswith("python3")


def test_python3_is_used_when_python_is_absent(tmp_path):
    _django_ok(tmp_path, "python3")
    result = _run('. "$HELPER"; sched_resolve_python; "$SCHED_PY" -m pytest -q',
                  path_dirs=[tmp_path], repo=REPO)
    assert "RAN python3 -m pytest -q" in result.stdout


def test_a_versioned_interpreter_is_found_on_path(tmp_path):
    _django_ok(tmp_path, "python3.13")
    result = _run('. "$HELPER"; sched_resolve_python; "$SCHED_PY" -c 1', path_dirs=[tmp_path], repo=REPO)
    assert "RAN python3.13" in result.stdout


def test_the_repo_virtualenv_beats_a_bare_path_search(tmp_path):
    venv = tmp_path / ".venv" / "bin"
    venv.mkdir(parents=True)
    _django_ok(venv, "python")
    _django_ok(tmp_path, "python3")
    result = _run('. "$HELPER"; sched_resolve_python; echo "CHOSE=$SCHED_PY"; "$SCHED_PY" -c 1',
                  path_dirs=[tmp_path], repo=tmp_path)
    assert "CHOSE=" in result.stdout and ".venv/bin/python" in result.stdout.split("CHOSE=")[1].splitlines()[0]


def test_a_candidate_that_cannot_import_django_is_not_selected(tmp_path):
    """The failure this exists for: `python3` present but bare, so the suite would die on
    `No module named pytest` several commands later."""
    _stub(tmp_path, "python3", body=(
        'case "$*" in *django*) echo "ModuleNotFoundError: No module named django" >&2; exit 1;; esac\n'
        'echo "RAN bare python3 $*"; exit 0'))
    result = _run('. "$HELPER"; sched_resolve_python; rc=$?; echo "rc=$rc SCHED_PY=${SCHED_PY:-}"; exit $rc',
                  path_dirs=[tmp_path], repo=REPO)
    assert "RAN bare python3" not in result.stdout
    assert result.returncode != 0


def test_the_refusal_names_the_override_instead_of_a_module_error(tmp_path):
    result = _run('. "$HELPER"; sched_resolve_python', path_dirs=[tmp_path], repo=REPO)
    assert result.returncode != 0
    assert "SCHED_PYTHON" in result.stderr + result.stdout


def test_test_fast_script_runs_on_a_python3_only_box(tmp_path):
    """End to end through the real script: it must reach pytest on the resolved
    interpreter instead of dying on `python: command not found`."""
    _django_ok(tmp_path, "python3")
    result = _run("bash scripts/test_fast.sh", path_dirs=[tmp_path], repo=REPO)
    assert result.returncode == 0, result.stderr
    assert "RAN python3" in result.stdout


def test_test_fast_still_runs_the_fast_gate_under_a_watchdog():
    """Resolution must not quietly cost the two properties the script had: the `not slow`
    selection and the 300s hang guard (which the inner runner enforces)."""
    text = (REPO / "scripts" / "test_fast.sh").read_text()
    assert '"-m", "not slow"' in text
    assert "timeout=300" in text and "124" in text


def test_quickstart_and_deploy_use_the_same_resolution(tmp_path):
    """Three scripts, one rule — otherwise `deploy.sh --check` and `test_fast.sh` disagree
    about which interpreter the project runs on."""
    for name in ("quickstart.sh", "deploy.sh"):
        text = (REPO / "scripts" / name).read_text()
        assert "sched_python.sh" in text, f"scripts/{name} does not source the helper"
        assert 'python manage.py' not in text, f"scripts/{name} still calls bare python"
