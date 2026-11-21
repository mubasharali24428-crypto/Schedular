"""A5 P71 — deploy/rollback script tests.

Boring coverage only: bash syntax, ordered steps via text presence, the
rollback restore core dry-run on tmp sqlite copies, and the executable bit.
The scripts are NEVER run against the real repo.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
DEPLOY = REPO / "scripts" / "deploy.sh"
ROLLBACK = REPO / "scripts" / "rollback.sh"
SMOKE = REPO / "scripts" / "smoke.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")


def test_deploy_syntax_ok():
    subprocess.run(["bash", "-n", str(DEPLOY)], check=True)


def test_rollback_syntax_ok():
    subprocess.run(["bash", "-n", str(ROLLBACK)], check=True)


def test_smoke_syntax_ok():
    subprocess.run(["bash", "-n", str(SMOKE)], check=True)


def test_scripts_executable_bit():
    assert os.access(DEPLOY, os.X_OK), "deploy.sh not executable"
    assert os.access(ROLLBACK, os.X_OK), "rollback.sh not executable"
    assert os.access(SMOKE, os.X_OK), "smoke.sh not executable"


# --- R0.4: the post-deploy smoke proves the access gate is ON -------------------------------

@pytest.fixture
def stub_app():
    """A stdlib HTTP server answering fixed statuses per path; yields (set_routes, base_url)."""
    routes = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            status = routes.get(self.path, 404)
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/accounts/login/")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield routes, f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()


def _smoke(base_url):
    env = {"PATH": os.environ["PATH"], "APP_URL": base_url, "PYTHON": sys.executable}
    return subprocess.run(["bash", str(SMOKE)], capture_output=True, text=True, env=env, timeout=60)


def test_smoke_passes_when_the_probes_answer_and_the_gate_is_on(stub_app):
    routes, url = stub_app
    routes.update({"/healthz/": 200, "/readyz/": 200, "/publish/": 302})
    proc = _smoke(url)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_smoke_fails_when_the_access_gate_is_off(stub_app):
    routes, url = stub_app
    routes.update({"/healthz/": 200, "/readyz/": 200, "/publish/": 200})  # anonymous 200 = wide open
    proc = _smoke(url)
    assert proc.returncode == 1
    assert "/publish/" in proc.stdout and "access gate is OFF" in proc.stdout


def test_smoke_fails_when_the_app_is_unhealthy_or_down(stub_app):
    routes, url = stub_app
    routes.update({"/healthz/": 503, "/readyz/": 200, "/publish/": 302})
    assert _smoke(url).returncode == 1
    assert _smoke("http://127.0.0.1:9").returncode == 1  # nothing listens on the discard port


@pytest.mark.parametrize("debug, refused", [("1", True), ("True", True), ("0", False), (None, False)])
def test_deploy_refuses_a_debug_env_before_touching_anything(tmp_path, debug, refused):
    (tmp_path / "scripts").mkdir()
    shutil.copy(DEPLOY, tmp_path / "scripts" / "deploy.sh")
    lines = ["DJANGO_SECRET_KEY=" + "k" * 40]
    if debug is not None:
        lines.append(f"DJANGO_DEBUG={debug}")
    (tmp_path / ".env").write_text("\n".join(lines) + "\n")
    proc = subprocess.run(["bash", str(tmp_path / "scripts" / "deploy.sh")], capture_output=True,
                          text=True, env={"PATH": os.environ["PATH"]}, timeout=60)
    assert ("DJANGO_DEBUG is on" in proc.stdout) is refused, proc.stdout + proc.stderr
    if refused:
        assert proc.returncode == 1
        assert not (tmp_path / "backups").exists(), "a refused deploy must not have started"


# A raw `cp db.sqlite3` is the regression these two scripts were rewritten to
# kill: a plain file copy of a live SQLite database leaves committed-but-
# uncheckpointed WAL pages behind. It is forbidden as the *first* argument of cp.
# Anchoring on the first argument rather than the literal "cp db.sqlite3" is
# deliberate: both scripts still name the forbidden operation in prose, and
# rollback.sh's legitimate restore `cp "${LATEST}" db.sqlite3` has db.sqlite3 as
# the *second* argument. A whole-file grep for "cp db.sqlite3" matched those
# comments and so passed for the wrong reason; stripping comments is not enough
# either — rollback.sh:68 is an echo of a banner that also names it.
RAW_CP = re.compile(r"^\s*cp\s+(?:-\S+\s+)*db\.sqlite3\b", re.MULTILINE)


def test_deploy_ordered_steps():
    text = DEPLOY.read_text()
    backup = text.index("bash scripts/backup.sh")
    migrate = text.index("manage.py migrate")
    seed_guard = text.index("not re-seeding")
    smoke = text.index("/healthz")
    assert backup < migrate < smoke
    assert migrate < seed_guard < smoke


def test_rollback_ordered_steps():
    text = ROLLBACK.read_text()
    backup_current = text.index("bash scripts/backup.sh")
    restore = text.index('cp "${LATEST}" db.sqlite3')
    smoke = text.index("/healthz")
    assert backup_current < restore < smoke


def test_deploy_backs_up_via_backup_script_not_raw_cp():
    """The backup-before-migrate invariant now hangs on the backup.sh call."""
    assert not RAW_CP.search(DEPLOY.read_text()), (
        "scripts/deploy.sh reintroduced a raw `cp db.sqlite3` — the WAL-unsafe "
        "plain file copy that scripts/backup.sh exists to replace"
    )


def test_rollback_preserves_via_backup_script_not_raw_cp():
    assert not RAW_CP.search(ROLLBACK.read_text()), (
        "scripts/rollback.sh reintroduced a raw `cp db.sqlite3` — only "
        '`cp "${LATEST}" db.sqlite3` (the restore itself) is allowed'
    )


def test_rollback_restore_core(tmp_path):
    backup = tmp_path / "db.2026-10-01.sqlite3"
    con = sqlite3.connect(backup)
    con.execute("CREATE TABLE t (id INTEGER)")
    con.execute("INSERT INTO t VALUES (1)")
    con.commit()
    con.close()
    current = tmp_path / "db.sqlite3"
    con = sqlite3.connect(current)
    con.execute("CREATE TABLE t (id INTEGER)")
    con.execute("INSERT INTO t VALUES (2)")
    con.commit()
    con.close()

    # The 3-line core of rollback.sh: pick latest, backup current, restore.
    latest = sorted(tmp_path.glob("db.*.sqlite3"))[-1]
    assert latest == backup
    shutil.copyfile(current, tmp_path / "db.19700101-000000.sqlite3")
    shutil.copyfile(latest, current)

    con = sqlite3.connect(current)
    try:
        assert con.execute("SELECT id FROM t").fetchone()[0] == 1
    finally:
        con.close()
    con = sqlite3.connect(tmp_path / "db.19700101-000000.sqlite3")
    try:
        assert con.execute("SELECT id FROM t").fetchone()[0] == 2
    finally:
        con.close()


# --- R2.1: restart is a required step; smoke proves the new code is the code answering ---------

def test_deploy_restarts_between_migrate_and_smoke_and_seeds_only_on_request():
    text = DEPLOY.read_text()
    assert text.index("manage.py migrate") < text.index('bash -c "$APP_RESTART_CMD"') < text.index("scripts/smoke.sh")
    assert 'if [ "$SEED_MOCK" -eq 1 ]' in text and "EXPECT_COMMIT=" in text


def test_deploy_refuses_without_a_restart_command(tmp_path):
    (tmp_path / "scripts").mkdir()
    shutil.copy(DEPLOY, tmp_path / "scripts" / "deploy.sh")
    (tmp_path / ".env").write_text("DJANGO_SECRET_KEY=" + "k" * 40 + "\n")
    proc = subprocess.run(["bash", str(tmp_path / "scripts" / "deploy.sh")], capture_output=True,
                          text=True, env={"PATH": os.environ["PATH"]}, timeout=60)
    assert proc.returncode == 1 and "APP_RESTART_CMD" in proc.stdout
    assert not (tmp_path / "backups").exists()


@pytest.mark.parametrize("served, expected_ok", [("abc123", True), ("old999", False)])
def test_smoke_checks_the_commit_the_process_reports(served, expected_ok):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"status": "ok", "commit": served}).encode() if self.path == "/healthz/" else b""
            self.send_response(302 if self.path == "/publish/" else 200)
            if self.path == "/publish/":
                self.send_header("Location", "/accounts/login/")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        env = {"PATH": os.environ["PATH"], "APP_URL": f"http://127.0.0.1:{server.server_port}",
               "PYTHON": sys.executable, "EXPECT_COMMIT": "abc123"}
        proc = subprocess.run(["bash", str(SMOKE)], capture_output=True, text=True, env=env, timeout=60)
    finally:
        server.shutdown()
        server.server_close()
    assert (proc.returncode == 0) is expected_ok, proc.stdout + proc.stderr


# --- deployment preflight: --check mode is read-only; env vars reach prod settings -----------

def _stub_repo(tmp_path, env_lines, python_body="exit 0"):
    """deploy.sh in a throwaway repo with a stub `python` first on PATH.

    `sched_python.sh` is copied too: since 2026-10-30 deploy.sh sources it to resolve the
    interpreter instead of assuming a bare `python`, so an incomplete copy of `scripts/`
    is exactly what its own guard refuses.
    """
    (tmp_path / "scripts").mkdir()
    shutil.copy(DEPLOY, tmp_path / "scripts" / "deploy.sh")
    shutil.copy(DEPLOY.parent / "sched_python.sh", tmp_path / "scripts" / "sched_python.sh")
    (tmp_path / ".env").write_text("\n".join(env_lines) + "\n")
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "python"
    stub.write_text("#!/bin/sh\n" + python_body + "\n")
    stub.chmod(0o755)
    return {"PATH": f"{bindir}:{os.environ['PATH']}"}


VALID_ENV = ["DJANGO_SECRET_KEY=" + "k" * 40, "DJANGO_DEBUG=0",
             'APP_RESTART_CMD="sudo systemctl restart scheduler"']


def test_deploy_check_mode_passes_on_a_valid_config_and_changes_nothing(tmp_path):
    env = _stub_repo(tmp_path, VALID_ENV)
    proc = subprocess.run(["bash", str(tmp_path / "scripts" / "deploy.sh"), "--check"],
                          capture_output=True, text=True, env=env, timeout=60)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "deployable" in proc.stdout
    for forbidden in ("== backup", "== migrate", "== restart", "git pull", "smoke.sh"):
        assert forbidden not in proc.stdout, forbidden
    assert not (tmp_path / "backups").exists()


def test_deploy_check_mode_flags_a_short_secret(tmp_path):
    env = _stub_repo(tmp_path, ["DJANGO_SECRET_KEY=short", "DJANGO_DEBUG=0", "APP_RESTART_CMD=true"])
    proc = subprocess.run(["bash", str(tmp_path / "scripts" / "deploy.sh"), "--check"],
                          capture_output=True, text=True, env=env, timeout=60)
    assert proc.returncode == 1
    assert "DJANGO_SECRET_KEY" in proc.stdout and "32" in proc.stdout


def test_deploy_check_mode_flags_model_drift(tmp_path):
    env = _stub_repo(tmp_path, VALID_ENV, python_body=(
        'case "$*" in\n'
        '  *makemigrations*) echo "Migrations for scheduler:" >&2; exit 1 ;;\n'
        'esac\n'
        'exit 0'))
    proc = subprocess.run(["bash", str(tmp_path / "scripts" / "deploy.sh"), "--check"],
                          capture_output=True, text=True, env=env, timeout=60)
    assert proc.returncode == 1
    assert "FAIL (repo)" in proc.stdout and "migration" in proc.stdout


def test_deploy_check_mode_flags_an_unreachable_database(tmp_path):
    (tmp_path / "db.sqlite3").write_bytes(b"")
    env = _stub_repo(tmp_path, VALID_ENV, python_body=(
        'case "$*" in\n'
        '  *showmigrations*) echo "OperationalError: unable to open database" >&2; exit 1 ;;\n'
        'esac\n'
        'exit 0'))
    proc = subprocess.run(["bash", str(tmp_path / "scripts" / "deploy.sh"), "--check"],
                          capture_output=True, text=True, env=env, timeout=60)
    assert proc.returncode == 1
    assert "FAIL (db)" in proc.stdout


def test_webhook_and_api_env_reach_production_settings():
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings", "DJANGO_DEBUG": "0",
           "DJANGO_SECRET_KEY": "k" * 40,
           "SCHED_API_TOKEN": "t" * 32,
           "SCHED_WEBHOOK_URL": "https://erp.example.edu/hook",
           "SCHED_WEBHOOK_SECRET": "s" * 32}
    code = ("from django.conf import settings as s;"
            "print(s.SCHED_API_TOKEN);print(s.SCHED_WEBHOOK_URL);print(s.SCHED_WEBHOOK_SECRET)")
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          env=env, cwd=REPO, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.splitlines() == ["t" * 32, "https://erp.example.edu/hook", "s" * 32]
