"""scripts/backup_pg.sh coverage — the Postgres counterpart drill (7.4).

Follows test_backup_script.py's sandbox contract where it applies: usage/
refusal tests run the script inside a tmp box so nothing real is reachable.
The full round-trip test needs a real Postgres server and the repo's
manage.py (the verification step is `manage.py verify_backup --backup`, which
pg_restores into a scratch database on that server), so it runs against the
DATABASE_URL given by the environment and skips when that is not Postgres.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "backup_pg.sh"
STAMPED = re.compile(r"^db\.\d{4}-\d{2}-\d{2}-\d{6}Z\.pgdump$")
PG_URL = os.environ.get("DATABASE_URL", "")

pytestmark = pytest.mark.django_db


def _tool_on_path(tool: str) -> bool:
    return shutil.which(tool) is not None


def _sandbox(tmp_path: Path) -> tuple[Path, Path]:
    box = tmp_path / "box"
    (box / "scripts").mkdir(parents=True)
    shutil.copyfile(SCRIPT, box / "scripts" / "backup_pg.sh")
    os.chmod(box / "scripts" / "backup_pg.sh", 0o755)
    backups = tmp_path / "backups"
    backups.mkdir()
    return box, backups


def _run(box: Path, env: dict, cwd: Path | None = None, **kw) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items()
            if k not in ("DATABASE_URL", "BACKUP_DIR", "BACKUP_REMOTE",
                         "BACKUP_REQUIRE_REMOTE", "BACKUP_KEEP_DAILY",
                         "BACKUP_KEEP_WEEKLY", "BACKUP_PRUNE", "BACKUP_LABEL")}
    base.update(env)
    workdir = cwd or box
    return subprocess.run(["bash", "scripts/backup_pg.sh"], cwd=workdir,
                          capture_output=True, text=True, env=base, **kw)


def test_pg_backup_script_syntax_and_exec_bit():
    assert os.access(SCRIPT, os.X_OK), "backup_pg.sh not executable"
    proc = subprocess.run(["bash", "-n", str(SCRIPT)], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr


def _load_pg_env():
    import importlib.util
    path = REPO / "scripts" / "pg_env.py"
    spec = importlib.util.spec_from_file_location("pg_env", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pg_env_lines(url):
    return {ln.split("=", 1)[0]: ln.split("=", 1)[1]
            for ln in _load_pg_env().pg_exports(url)}


def test_pg_env_parser_handles_integer_port():
    """Regression: urlparse returns .port as an int. The old inline lambda
    called (v or "").replace(...), so PGPORT (an int) raised AttributeError,
    the heredoc aborted, NO PG* exported, and pg_dump silently fell back to
    localhost with no password. Runs in the fast gate on both DB jobs —
    needs no live server."""
    lines = _pg_env_lines(
        "postgres://sentry:s3cr3t@localhost:5432/scheduler?sslmode=disable")
    assert lines == {
        "export PGHOST": "'localhost'",
        "export PGPORT": "'5432'",
        "export PGUSER": "'sentry'",
        "export PGPASSWORD": "'s3cr3t'",
        "export PGDATABASE": "'scheduler'",
    }


def test_pg_env_parser_keeps_empty_password_and_escapes_quotes():
    lines = _pg_env_lines("postgres://od\"b:@dbhost/prod")
    assert lines["export PGPASSWORD"] == "''"          # empty password stays empty
    assert lines["export PGPORT"] == "''"              # absent port
    assert lines["export PGUSER"] == "'od\"b'"          # double quote preserved (single-quote shell safe)


def test_pg_backup_refuses_without_database_url(tmp_path):
    box, _ = _sandbox(tmp_path)
    proc = _run(box, {"DATABASE_URL": "", "PATH": os.environ["PATH"]})
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "DATABASE_URL is not set" in proc.stdout


def test_pg_backup_refuses_missing_pg_tools(tmp_path):
    """With DATABASE_URL set, every required client binary must be checked for
    BEFORE anything runs: a half-installed box must fail loudly, not dump half
    a database or fall back to something silent."""
    if not _tool_on_path("pg_dump"):
        pytest.skip("pg_dump not installed — the refuse-missing-tool path is its only path anyway")
    box, _ = _sandbox(tmp_path)
    farm = tmp_path / "bin"
    farm.mkdir()
    for tool in ("bash", "sh", "python3"):
        src = shutil.which(tool)
        if src:
            os.symlink(src, farm / tool)
    # pg_dump etc. deliberately absent from the farm.
    proc = _run(box, {"DATABASE_URL": "postgres:///no_such_db_p7",
                      "PATH": str(farm)})
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "not found on PATH" in proc.stdout


@pytest.mark.skipif(not PG_URL.startswith("postgres"),
                    reason="full drill needs DATABASE_URL pointing at Postgres")
@pytest.mark.skipif(not all(_tool_on_path(t) for t in
                            ("pg_dump", "pg_restore", "createdb", "dropdb")),
                    reason="Postgres client tools required")
def test_pg_backup_drill_roundtrip_prunes_and_manifests(tmp_path):
    """The real drill: dump the configured database, restore-verify it, keep
    retention, write the manifest. Runs the repo script from the repo root —
    the verification step is `manage.py verify_backup --backup`, which needs
    the project — with BACKUP_DIR redirected into tmp_path so the repo's
    backups/ is never touched. The pg script refuses to run without a
    Postgres DATABASE_URL, so the SQLite fixture contract (db.sqlite3) does
    not apply here. verify_backup audits into the configured database: that
    is the drill's contract in production too.
    Asserts the produced file is non-empty, the previous-day file is pruned,
    and the manifest documents the method."""
    box, backups = _sandbox(tmp_path)  # only for an isolated BACKUP_DIR
    # An older dump in the script's own naming scheme: retention (1 daily kept)
    # must prune it once the new backup lands.
    stale = backups / "db.2020-01-01-000000Z.pgdump"
    stale.write_bytes(b"stale drill fixture")
    env = {"DATABASE_URL": PG_URL,
           "BACKUP_DIR": str(backups),
           "BACKUP_KEEP_DAILY": "1", "BACKUP_KEEP_WEEKLY": "0",
           "BACKUP_LABEL": "pytest p7 drill"}
    proc = _run(box, env, cwd=REPO, timeout=300)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    produced = sorted(p.name for p in backups.glob("db.*.pgdump"))
    assert len(produced) == 1 and STAMPED.match(produced[0])
    assert (backups / produced[0]).stat().st_size > 0
    assert not stale.exists(), "retention did not prune the stale drill file"
    manifest = {}
    for line in (backups / "LAST_BACKUP.txt").read_text().splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            manifest[key.strip()] = value.strip()
    assert manifest["method"] == "pg_dump -Fc + restore-verify (manage.py verify_backup)"
    assert manifest["integrity"] == "ok (pg_restore into scratch, probes answered)"
    assert manifest["label"] == "pytest p7 drill"
    assert "RESTORE OK" in proc.stdout
