"""scripts/backup.sh coverage, plus the rollback gate that depends on it.

Sandbox contract — no test here can reach the live BASE_DIR/db.sqlite3:

* Every test runs against its own `scratch` box: `tmp_path/box/` holding
  byte-identical copies of backup.sh / rollback.sh in `tmp_path/box/scripts/`.
  Both scripts execute `cd "$(dirname "$0")/.."` as their first working line,
  so their cwd is `tmp_path/box` — inside pytest's tmp_path, never the repo.
  Even a relative path could not escape.
* `_env()` copies os.environ, drops every backup.sh input var (BACKUP_REMOTE
  above all, so a developer's real off-box target can never be rsynced into),
  then sets DB_PATH and BACKUP_DIR to absolute paths inside tmp_path.
* config/settings.py hardcodes DATABASES to BASE_DIR / "db.sqlite3" and reads
  no db-path env var, so DB_PATH is the only lever the script has — and it is
  always set explicitly. Nothing in this file opens the live file at all.

External binaries. Missing tool = pytest.skip with the reason, never a failure:
`bash` (module-level), the `sqlite3` CLI (backup.sh's primary copy path AND its
integrity gate; without it the script silently takes the python3 fallback, so
these tests would assert against the wrong code path), `rsync` (off-box test
only), and a `date` that can parse YYYY-MM-DD (retention test only).

Binary pinning. The (14) bug this module guards against is binary-dependent —
stock macOS /usr/bin/sqlite3 (3.51.0) refuses a read-only open of a
sidecar-less WAL database while newer builds (3.51.2+) open it fine, and the
sqlite3 that the macOS system python (/usr/bin/python3) links is the strict
3.51.0 too. A test that runs against whichever binary happens to be first on
PATH asserts the passing branch of a binary-dependent gate and goes green on
a script that is broken on every box using the system binary. So every test
below that exercises such a gate runs the scripts through a symlink farm
(_bin_farm): a directory of symlinks used as the entire PATH, with sqlite3
pinned to a build of a known class (or absent altogether, which forces the
scripts' python3 fallback), and python3 pinned when the fallback's own sqlite
build matters.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import http.server
import os
import re
import shutil
import sqlite3
import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parent.parent
BACKUP = REPO / "scripts" / "backup.sh"
ROLLBACK = REPO / "scripts" / "rollback.sh"

RUN_TIMEOUT = 180
STAMPED = re.compile(r"^db\.\d{4}-\d{2}-\d{2}-\d{6}Z\.sqlite3$")

# Every var backup.sh reads from the environment. Stripped from the inherited
# os.environ before anything is set, so a developer's shell can never redirect a
# backup at real data or a real off-box host.
BACKUP_ENV_VARS = (
    "DB_PATH",
    "BACKUP_DIR",
    "BACKUP_REMOTE",
    "BACKUP_REQUIRE_REMOTE",
    "BACKUP_KEEP_DAILY",
    "BACKUP_KEEP_WEEKLY",
    "BACKUP_PRUNE",
    "BACKUP_LABEL",
    "DATABASE_URL",
    # Not read by config/settings.py today; scrubbed defensively so a future
    # settings change cannot make one of these reach out of tmp_path.
    "DJANGO_DB_NAME",
    "SQLITE_PATH",
)

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash not available")


# --------------------------------------------------------------------------
# host capability guards
# --------------------------------------------------------------------------
def _require_sqlite3():
    if shutil.which("sqlite3") is None:
        pytest.skip(
            "sqlite3 CLI not installed — backup.sh would silently take its "
            "python3 Connection.backup() fallback instead of the tested path"
        )


def _require_rsync():
    if shutil.which("rsync") is None:
        pytest.skip("rsync not installed — the off-box push path is untestable here")


def _require_date():
    for argv in (["-u", "-d", "2026-01-15"], ["-u", "-j", "-f", "%Y-%m-%d", "2026-01-15"]):
        if subprocess.run(["date", *argv, "+%j"], capture_output=True).returncode == 0:
            return
    pytest.skip(
        "neither GNU nor BSD `date` parses YYYY-MM-DD — backup.sh's weekly "
        "buckets would all read 'unclassifiable' and nothing would ever prune"
    )


# --------------------------------------------------------------------------
# harness
# --------------------------------------------------------------------------
def _scratch_box(root: Path) -> Path:
    """A throwaway 'box': the scripts, copied, rooted in a pytest tmp_path."""
    box = root / "box"
    (box / "scripts").mkdir(parents=True, exist_ok=True)
    shutil.copy2(BACKUP, box / "scripts" / "backup.sh")
    shutil.copy2(ROLLBACK, box / "scripts" / "rollback.sh")
    return box


def _env(db_path: Path, backup_dir: Path, **overrides: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in BACKUP_ENV_VARS}
    env.update({
        "DB_PATH": str(db_path),
        "BACKUP_DIR": str(backup_dir),
        "BACKUP_REMOTE": "",            # empty == unset for ${BACKUP_REMOTE:-}
        "BACKUP_REQUIRE_REMOTE": "0",
        "BACKUP_KEEP_DAILY": "7",
        "BACKUP_KEEP_WEEKLY": "4",
        "BACKUP_PRUNE": "1",
    })
    env.update(overrides)
    return env


def _run_backup(box: Path, db_path: Path, backup_dir: Path, **overrides: str):
    return subprocess.run(
        ["bash", str(box / "scripts" / "backup.sh")],
        env=_env(db_path, backup_dir, **overrides),
        cwd=str(box),
        capture_output=True, text=True, timeout=RUN_TIMEOUT,
    )


def _make_db(path: Path, rows: int = 25) -> list[str]:
    con = sqlite3.connect(path)
    try:
        con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        values = [f"row-{i}" for i in range(rows)]
        con.executemany("INSERT INTO t (v) VALUES (?)", [(v,) for v in values])
        con.commit()
    finally:
        con.close()
    return values


def _rows(path: Path) -> list[tuple]:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return con.execute("SELECT id, v FROM t ORDER BY id").fetchall()
    finally:
        con.close()


def _integrity(path: Path) -> str:
    proc = subprocess.run(
        ["sqlite3", f"file:{path}?mode=ro", "PRAGMA integrity_check;"],
        capture_output=True, text=True, timeout=60,
    )
    return proc.stdout.strip()


def _sha(path: Path) -> tuple[int, str]:
    data = path.read_bytes()
    return len(data), hashlib.sha256(data).hexdigest()


def _fingerprint(rows: list[tuple]) -> str:
    """Content identity of a table: what it holds, independent of page layout,
    of how much of it happens to be WAL-resident, and of the file's bytes."""
    digest = hashlib.sha256()
    for row in sorted(rows):
        digest.update(repr(row).encode())
    return digest.hexdigest()


def _produced(backup_dir: Path) -> list[str]:
    """Backups this script could have written: its own db.<STAMP>.sqlite3 scheme."""
    if not backup_dir.exists():
        return []
    return sorted(p.name for p in backup_dir.iterdir()
                  if p.is_file() and STAMPED.match(p.name))


def _manifest(backup_dir: Path) -> dict[str, str]:
    text = (backup_dir / "LAST_BACKUP.txt").read_text()
    out = {}
    for line in text.splitlines():
        if ":" in line:
            key, _, value = line.partition(":")
            out[key.strip()] = value.strip()
    return out


def _today() -> dt.date:
    return dt.datetime.now(dt.timezone.utc).date()


def _dated(offset_days: int) -> str:
    return (_today() - dt.timedelta(days=offset_days)).isoformat()


# --------------------------------------------------------------------------
# binary pinning — the (14) refusal is binary-dependent
# --------------------------------------------------------------------------
# Every tool the two scripts invoke, so a farm can serve as the entire
# PATH. `od` is backup.sh's WAL-header probe; `python` (not just
# python3) because rollback.sh's probe() fallback calls it.
_FARM_TOOLS = (
    "bash", "cp", "curl", "date", "dirname", "head", "grep", "ls",
    "mkdir", "od", "python", "python3", "rm", "sed", "tr", "wc",
)


def _wal_source_without_sidecars(path: Path, rows: int = 25) -> list[str]:
    """A WAL-mode database whose server has stopped cleanly: the header's
    write/read version bytes are 2 (WAL), every committed row is in the
    main file, and no -wal/-shm sidecar exists — precisely the state that
    stock sqlite3 builds refuse to open read-only."""
    con = sqlite3.connect(path)
    try:
        assert con.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() == "wal"
        con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        values = [f"row-{i}" for i in range(rows)]
        con.executemany("INSERT INTO t (v) VALUES (?)", [(v,) for v in values])
        con.commit()
        con.execute("PRAGMA wal_checkpoint(FULL)")
    finally:
        con.close()    # a clean close checkpoints and removes the sidecars
    assert not (path.parent / (path.name + "-wal")).exists(), (
        "fixture is broken: the -wal was not checkpointed away")
    return values


def _classify_sqlite3(binary: Path, scratch: Path) -> str:
    """'strict' if this build refuses a read-only open of a sidecar-less
    WAL database (stock 3.51.0), 'permissive' if it opens it (3.51.2+)."""
    scratch.mkdir(parents=True, exist_ok=True)
    db = scratch / "probe.sqlite3"
    _wal_source_without_sidecars(db)
    proc = subprocess.run(
        [str(binary), f"file:{db}?mode=ro", "SELECT 1;"],
        capture_output=True, text=True, timeout=60,
    )
    return "strict" if proc.returncode != 0 else "permissive"


def _classify_python3(binary: Path, scratch: Path) -> str:
    """The same classification for a python3 interpreter, via the stdlib
    sqlite3 it links."""
    scratch.mkdir(parents=True, exist_ok=True)
    db = scratch / "probe.sqlite3"
    _wal_source_without_sidecars(db)
    code = (
        "import sqlite3\n"
        f"con = sqlite3.connect('file:{db}?mode=ro', uri=True)\n"
        "con.execute('SELECT 1;').fetchone()\n"
        "con.close()\n"
    )
    proc = subprocess.run([str(binary), "-c", code],
                          capture_output=True, text=True, timeout=60)
    return "strict" if proc.returncode != 0 else "permissive"


def _builds_on_path(name: str, classify, tmp_path: Path) -> dict[str, Path]:
    """Every `name` binary reachable on PATH, deduplicated by real path and
    classified into {'strict': ..., 'permissive': ...}."""
    found: dict[str, Path] = {}
    seen: set[str] = set()
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        cand = Path(entry) / name
        if not cand.is_file() or not os.access(cand, os.X_OK):
            continue
        try:
            real = str(cand.resolve())
        except OSError:
            continue
        if real in seen:
            continue
        seen.add(real)
        found[classify(cand, tmp_path / f"probe-{name}-{len(seen)}")] = cand
    return found


def _sqlites(tmp_path: Path) -> dict[str, Path]:
    return _builds_on_path("sqlite3", _classify_sqlite3, tmp_path)


def _strict_python3(tmp_path: Path) -> Path | None:
    """A python3 whose sqlite3 is as strict as the stock CLI, if one is on
    PATH (the macOS system python is)."""
    return _builds_on_path("python3", _classify_python3, tmp_path).get("strict")


def _bin_farm(root: Path, *, sqlite3: Path | None = None,
              python3: Path | None = None,
              drop_sqlite3: bool = False) -> str:
    """A directory of symlinks to use as the entire PATH: every tool the
    scripts invoke, with sqlite3 pinned to a chosen build or absent
    altogether (drop_sqlite3, which forces the python3 fallback), and
    python3/python pinned when the fallback's own sqlite build is under
    test."""
    farm = root / "farm"
    farm.mkdir(parents=True, exist_ok=True)
    for tool in _FARM_TOOLS:
        src = shutil.which(tool)
        if src is not None:
            (farm / tool).symlink_to(src)
    if drop_sqlite3:
        (farm / "sqlite3").unlink(missing_ok=True)
    elif sqlite3 is not None:
        (farm / "sqlite3").symlink_to(sqlite3)
    if python3 is not None:
        for name in ("python3", "python"):
            (farm / name).unlink(missing_ok=True)
            (farm / name).symlink_to(python3)
    return str(farm)


def _run_rollback(box: Path, live: Path, backups: Path, app_url: str,
                  path: str | None = None):
    env = {k: v for k, v in os.environ.items() if k not in BACKUP_ENV_VARS}
    env.update({"APP_URL": app_url, "DB_PATH": str(live),
                "BACKUP_DIR": str(backups), "BACKUP_REMOTE": ""})
    if path is not None:
        env["PATH"] = path
    return subprocess.run(["bash", str(box / "scripts" / "rollback.sh")],
                          env=env, cwd=str(box),
                          capture_output=True, text=True, timeout=RUN_TIMEOUT)


class _ProbeHandler(http.server.BaseHTTPRequestHandler):
    """Answers 200 on every path, so rollback.sh's healthz/readyz smoke
    probes succeed and the positive path can reach its documented exit 0."""

    def do_GET(self):
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):      # keep pytest output clean
        pass


@contextlib.contextmanager
def _answering_app():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ProbeHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture()
def scratch(tmp_path) -> Path:
    return _scratch_box(tmp_path)


# --------------------------------------------------------------------------
# the script itself
# --------------------------------------------------------------------------
def test_backup_syntax_ok():
    subprocess.run(["bash", "-n", str(BACKUP)], check=True, timeout=60)


def test_backup_executable_bit():
    assert os.access(BACKUP, os.X_OK), "backup.sh not executable"


# --------------------------------------------------------------------------
# happy path — produced, byte-valid, integrity-checked
# --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def happy(tmp_path_factory):
    _require_sqlite3()
    box = _scratch_box(tmp_path_factory.mktemp("happy"))
    db = box / "db.sqlite3"
    values = _make_db(db)
    backups = box / "backups"
    proc = _run_backup(box, db, backups)
    return SimpleNamespace(box=box, db=db, backups=backups, values=values, proc=proc)


def test_backup_is_produced_and_byte_valid(happy):
    """[1] The backup exists and holds the same rows as the source."""
    assert happy.proc.returncode == 0, happy.proc.stdout + happy.proc.stderr
    produced = _produced(happy.backups)
    assert len(produced) == 1, f"expected exactly one backup, got {produced}"
    dest = happy.backups / produced[0]
    assert dest.is_file() and dest.stat().st_size > 0
    assert _rows(dest) == [(i, v) for i, v in enumerate(happy.values, start=1)]
    manifest = _manifest(happy.backups)
    assert manifest["destination"].endswith(produced[0])
    assert manifest["source"] == str(happy.db)
    assert int(manifest["size_bytes"]) == dest.stat().st_size


def test_backup_passes_pragma_integrity_check(happy):
    """[2] The script's own gate ran, and the file really does verify."""
    assert happy.proc.returncode == 0, happy.proc.stdout + happy.proc.stderr
    assert "verified: PRAGMA integrity_check = ok" in happy.proc.stdout
    assert _integrity(happy.backups / _produced(happy.backups)[0]) == "ok"
    assert _manifest(happy.backups)["integrity"] == "ok (PRAGMA integrity_check)"


# --------------------------------------------------------------------------
# [3] WAL-safe: read-only source, nothing mutated, WAL-resident commits captured
# --------------------------------------------------------------------------
def test_backup_is_wal_safe_and_leaves_the_source_untouched(scratch):
    _require_sqlite3()
    db = scratch / "db.sqlite3"
    writer = sqlite3.connect(db)
    try:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() == "wal"
        writer.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        writer.execute("INSERT INTO t (v) VALUES ('in-main-file')")
        writer.commit()
        writer.execute("PRAGMA wal_checkpoint(FULL)")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.executemany(
            "INSERT INTO t (v) VALUES (?)", [(f"wal-only-{i}",) for i in range(300)])
        writer.commit()
        live_rows = writer.execute("SELECT COUNT(*) FROM t").fetchone()[0]
        assert live_rows == 301, "fixture is broken: unexpected row count"
        assert (scratch / "db.sqlite3-wal").stat().st_size > 0, (
            "fixture is broken: the WAL is empty, so this test would prove nothing")

        before = {p.name: _sha(p) for p in sorted(scratch.glob("db.sqlite3*"))}
        before_rows = _rows(db)
        before_fingerprint = _fingerprint(before_rows)

        # Control: what the old inline `cp db.sqlite3` did. Proves the WAL
        # residency is real, so the assertions below are not vacuous. The fixture
        # leaves exactly one row in the main file and the other 300 in the WAL, so
        # this is the whole 1-vs-301 contrast: the failure mode backup.sh exists to
        # stop. Pinned to the exact numbers so the message says which way it broke.
        control = scratch / "control-plain-cp.sqlite3"
        shutil.copyfile(db, control)
        control_rows = len(_rows(control))
        assert (control_rows, len(before_rows)) == (1, 301), (
            f"control is broken: a plain cp saw {control_rows} rows and the "
            f"source reads {len(before_rows)}. Nothing was WAL-resident, so the "
            "backup assertions below prove nothing")

        backups = scratch / "backups"
        proc = _run_backup(scratch, db, backups)
        assert proc.returncode == 0, proc.stdout + proc.stderr

        dest = backups / _produced(backups)[0]
        backed_up = _rows(dest)
        assert len(backed_up) == live_rows == 301, (
            f"the online backup API missed WAL-resident commits: it captured "
            f"{len(backed_up)} of {live_rows} rows. A cp would not have got "
            "here, but neither would a broken backup path")
        assert backed_up == before_rows, "the backup is not a faithful copy of the source"

        # Sampled while the writer is still open: closing it would checkpoint the
        # WAL and delete the sidecars, which is the writer's doing, not the script's.
        #
        # "Untouched" is asserted as the property that matters -- on the SOURCE,
        # in its content -- not as byte identity of one file. A checkpoint is a
        # legitimate, non-destructive SQLite event: it folds committed -wal rows
        # into the main database and truncates the -wal, so the main file changing
        # is a consequence of data having been committed, never evidence that the
        # backup damaged anything. A row going missing is. So: the source must
        # still verify, must still hold every committed row, and must hold the
        # same rows.
        after_rows = _rows(db)
        assert len(after_rows) == live_rows == 301, (
            f"backup.sh lost rows: the source held {live_rows} before the run and "
            f"{len(after_rows)} after it")
        assert _fingerprint(after_rows) == before_fingerprint, (
            "backup.sh altered what the source holds, not merely how it is laid out")
        source_integrity = _integrity(db)
        assert source_integrity == "ok", (
            f"the source no longer verifies after the backup: {source_integrity}")

        # The sharper half, kept: the script opened the source mode=ro, so nothing
        # it does may write the source. No checkpoint can legitimately fire here --
        # a read-only connection cannot take the checkpoint lock, the fixture
        # disabled the writer's autocheckpoint, and the writer is still open -- so
        # db.sqlite3 and its -wal must come out bit-for-bit identical. This is the
        # only assertion here that catches the script quietly opening the source
        # read-write to "go faster": the row checks above cannot, because a
        # checkpoint loses nothing. A read-only connection does rewrite the
        # shared-memory read-marks in -shm; that is not database content.
        after = {p.name: _sha(p) for p in sorted(scratch.glob("db.sqlite3*"))}
        for name in ("db.sqlite3", "db.sqlite3-wal"):
            assert after[name] == before[name], f"backup.sh mutated {name}"
        assert sorted(after) == sorted(before), "backup.sh added/removed source sidecars"
    finally:
        writer.close()


# --------------------------------------------------------------------------
# [4] a source that is not a usable database fails loudly, leaving nothing behind
# --------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["plain_text", "truncated_header"])
def test_bad_source_exits_nonzero_and_leaves_no_file_rollback_could_pick_up(scratch, kind):
    """[4] The file rollback.sh's `ls -t backups/*.sqlite3` would select must not exist."""
    _require_sqlite3()
    db = scratch / "source.sqlite3"
    if kind == "plain_text":
        db.write_bytes(b"this is plain text, it is definitely not a database\n" * 64)
    else:
        good = scratch / "good.sqlite3"
        _make_db(good, rows=200)
        db.write_bytes(good.read_bytes()[:3000])
        good.unlink()

    backups = scratch / "backups"
    proc = _run_backup(scratch, db, backups)

    assert proc.returncode != 0, "a non-database source must not exit 0"
    assert "FAIL" in proc.stdout, proc.stdout
    assert not list(backups.glob("*.sqlite3")), (
        f"rollback.sh would pick this up as the latest backup: {_produced(backups)}")
    assert not list(backups.glob("db.*")), (
        "a partial copy or its -wal/-shm sidecars survived the failed backup")


def test_corrupt_source_is_deleted_by_the_integrity_gate(scratch):
    """[4b] `.backup` can succeed on a page-level-corrupt source; the integrity
    gate is the second line of defence and must delete the copy it rejects."""
    _require_sqlite3()
    db = scratch / "corrupt.sqlite3"
    _make_db(db, rows=400)
    with db.open("r+b") as fh:            # wreck pages past the header
        fh.seek(4096)
        fh.write(b"\xde\xad\xbe\xef" * 512)
    assert _integrity(db) != "ok", "fixture is broken: the source still verifies"

    backups = scratch / "backups"
    proc = _run_backup(scratch, db, backups)

    assert proc.returncode == 1, (
        f"documented contract is exit 1; got {proc.returncode}. "
        f"backup.sh:105 assigns the integrity_check output without `|| true`, "
        f"so `set -e` kills the script with sqlite3's own exit code before the "
        f"comparison at backup.sh:119.\n{proc.stdout}{proc.stderr}")
    assert "FAIL" in proc.stdout, proc.stdout
    assert not list(backups.glob("*.sqlite3")), (
        f"a corrupt backup survived: {_produced(backups)}")
    assert not list(backups.glob("db.*"))


# --------------------------------------------------------------------------
# [5] retention: 7 daily + 4 weekly, foreign files never touched
# --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def retention(tmp_path_factory):
    _require_sqlite3()
    _require_date()
    box = _scratch_box(tmp_path_factory.mktemp("retention"))
    db = box / "db.sqlite3"
    _make_db(db, rows=5)
    backups = box / "backups"
    backups.mkdir()

    # Newest-first by mtime, and day-descending, so the script's `ls -t` walk
    # and its calendar-day buckets agree. Offsets 1-6 are the six days that fill
    # the daily quota once the freshly-made backup takes today; 13/20/27/34 are
    # the four weekly buckets that survive after the daily quota is spent; 41/48/55
    # are past both quotas. 7-day spacing makes each of those a distinct bucket,
    # so the expected outcome does not depend on where the week boundary falls.
    offsets = [1, 2, 3, 4, 5, 6, 13, 20, 27, 34, 41, 48, 55]
    now = dt.datetime.now(dt.timezone.utc).timestamp()
    seeded = []
    for i, offset in enumerate(offsets):
        name = f"db.{_dated(offset)}-000000Z.sqlite3"
        path = backups / name
        path.write_bytes(b"seeded stand-in")
        stamp = now - (i + 1) * 3600          # all safely older than the real run
        os.utime(path, (stamp, stamp))
        seeded.append(name)

    foreign = [
        "notes.txt",                          # unrelated note
        "db.good.sqlite3",                    # hand-copy from a rollback drill
        "LAST_BACKUP_SEED.txt",               # unrelated file next to the manifest
        "db.2026-01-01-000000Z.sqlite3.bak",  # right shape, wrong suffix
        "db.9999-99-99-000000Z.sqlite3",      # matches the glob, unparseable date
    ]
    for i, name in enumerate(foreign):
        path = backups / name
        path.write_bytes(b"not this script's business")
        stamp = now - (100 + i) * 3600
        os.utime(path, (stamp, stamp))

    proc = _run_backup(box, db, backups)
    return SimpleNamespace(
        box=box, backups=backups, proc=proc, seeded=seeded, foreign=foreign,
        produced=_produced(backups),
    )


def test_retention_keeps_newest_seven_days_and_four_weekly_buckets(retention):
    assert retention.proc.returncode == 0, retention.proc.stdout + retention.proc.stderr
    fresh = Path(_manifest(retention.backups)["destination"]).name
    expected_survive = {
        fresh,
        f"db.{_dated(1)}-000000Z.sqlite3",
        f"db.{_dated(2)}-000000Z.sqlite3",
        f"db.{_dated(3)}-000000Z.sqlite3",
        f"db.{_dated(4)}-000000Z.sqlite3",
        f"db.{_dated(5)}-000000Z.sqlite3",
        f"db.{_dated(6)}-000000Z.sqlite3",
        f"db.{_dated(13)}-000000Z.sqlite3",
        f"db.{_dated(20)}-000000Z.sqlite3",
        f"db.{_dated(27)}-000000Z.sqlite3",
        f"db.{_dated(34)}-000000Z.sqlite3",
    }
    expected_prune = {f"db.{_dated(o)}-000000Z.sqlite3" for o in (41, 48, 55)}
    owned = set(retention.produced) - set(retention.foreign)
    assert owned == expected_survive, (
        "survivors differ from 7 newest days + 4 newest weekly buckets; "
        f"missing={sorted(expected_survive - owned)} "
        f"extra={sorted(owned - expected_survive)}")
    assert not expected_prune & owned
    assert "retention: keep 7 daily + 4 weekly · 11 kept · 3 pruned" in retention.proc.stdout


def test_retention_never_deletes_foreign_files_or_hand_copies(retention):
    assert retention.proc.returncode == 0, retention.proc.stdout + retention.proc.stderr
    missing = [n for n in retention.foreign if not (retention.backups / n).is_file()]
    assert not missing, f"retention deleted files it does not own: {missing}"


def test_retention_prune_disabled_keeps_everything(tmp_path):
    _require_sqlite3()
    box = _scratch_box(tmp_path)
    db = box / "db.sqlite3"
    _make_db(db)
    backups = box / "backups"
    backups.mkdir()
    old = backups / f"db.{_dated(400)}-000000Z.sqlite3"
    old.write_bytes(b"ancient")
    stamp = dt.datetime.now(dt.timezone.utc).timestamp() - 400 * 86400
    os.utime(old, (stamp, stamp))

    proc = _run_backup(box, db, backups, BACKUP_PRUNE="0")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert old.is_file(), "BACKUP_PRUNE=0 still pruned"
    assert "pruning disabled" in proc.stdout


# --------------------------------------------------------------------------
# [6] off-box: the operator-was-warned path, and the satisfied path
# --------------------------------------------------------------------------
def test_require_remote_without_remote_exits_nonzero_after_warning(tmp_path):
    """[6] BACKUP_REQUIRE_REMOTE=1 with BACKUP_REMOTE unset must fail loudly."""
    _require_sqlite3()
    box = _scratch_box(tmp_path)
    db = box / "db.sqlite3"
    _make_db(db)
    backups = box / "backups"

    proc = _run_backup(box, db, backups, BACKUP_REMOTE="", BACKUP_REQUIRE_REMOTE="1")

    assert proc.returncode != 0, "BACKUP_REQUIRE_REMOTE=1 was ignored"
    assert "WARNING — NO OFF-BOX COPY WAS MADE" in proc.stdout, proc.stdout
    assert _manifest(backups)["off_box_copy"].startswith("SKIPPED")
    assert "BACKUP_REQUIRE_REMOTE=1" in proc.stdout


def test_off_box_push_is_checksum_verified(tmp_path):
    """The off-box path, against a local directory standing in for the remote."""
    _require_sqlite3()
    _require_rsync()
    box = _scratch_box(tmp_path)
    db = box / "db.sqlite3"
    values = _make_db(db)
    backups = box / "backups"
    remote = box / "offsite"
    remote.mkdir()

    proc = _run_backup(box, db, backups,
                       BACKUP_REMOTE=str(remote), BACKUP_REQUIRE_REMOTE="1")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    dest = backups / _produced(backups)[0]
    pushed = sorted(p.name for p in remote.glob("db.*.sqlite3"))
    assert pushed == [dest.name]
    assert _sha(remote / dest.name) == _sha(dest)
    assert len(_rows(remote / dest.name)) == len(values)
    assert _manifest(backups)["off_box_copy"].startswith("PUSHED + checksum-verified")


# --------------------------------------------------------------------------
# [7] rollback.sh refuses a bad backup instead of overwriting the live DB
# --------------------------------------------------------------------------
def test_rollback_refuses_to_overwrite_the_live_db_with_a_corrupt_backup(tmp_path):
    _require_sqlite3()
    box = _scratch_box(tmp_path)
    live = box / "db.sqlite3"
    _make_db(live, rows=3)
    backups = box / "backups"
    backups.mkdir()
    corrupt = backups / "db.2026-10-01-000000Z.sqlite3"
    corrupt.write_bytes(b"SQLITE FORMAT 3 -- but the pages behind it are lies\n" * 64)
    stamp = dt.datetime.now(dt.timezone.utc).timestamp() + 60
    os.utime(corrupt, (stamp, stamp))

    before = _sha(live)
    env = {k: v for k, v in os.environ.items() if k not in BACKUP_ENV_VARS}
    env.update({"APP_URL": "http://127.0.0.1:1", "DB_PATH": str(live),
                "BACKUP_DIR": str(backups), "BACKUP_REMOTE": ""})
    proc = subprocess.run(["bash", str(box / "scripts" / "rollback.sh")],
                          env=env, cwd=str(box),
                          capture_output=True, text=True, timeout=RUN_TIMEOUT)

    assert proc.returncode != 0, "rollback.sh restored a file that fails integrity_check"
    assert "refusing to overwrite db.sqlite3" in proc.stdout, proc.stdout
    assert _sha(live) == before, "the live database was modified despite the refusal"
    assert len(_rows(live)) == 3


# --------------------------------------------------------------------------
# [8] a missing source database is a skip, not a failure
# --------------------------------------------------------------------------
def test_missing_source_database_is_a_skip_not_a_failure(tmp_path):
    """The author reported this skips; `set -e` must not turn it into an error."""
    box = _scratch_box(tmp_path)
    backups = box / "backups"

    proc = _run_backup(box, box / "absent.sqlite3", backups)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.startswith("SKIPPED:")
    assert "no database at" in proc.stdout
    assert _produced(backups) == []
    assert not backups.exists(), "the skip path created a backup directory"


# --------------------------------------------------------------------------
# R2.2 -- owner-only files, and a loud refusal when the app is not on SQLite
# --------------------------------------------------------------------------
def test_backup_files_are_owner_only(happy):
    dest = happy.backups / _produced(happy.backups)[0]
    assert oct(dest.stat().st_mode & 0o777) == "0o600"
    assert oct(happy.backups.stat().st_mode & 0o777) == "0o700"
    assert oct((happy.backups / "LAST_BACKUP.txt").stat().st_mode & 0o777) == "0o600"


def test_database_url_set_is_a_failure_not_a_skip(tmp_path):
    box = _scratch_box(tmp_path)
    proc = _run_backup(box, box / "absent.sqlite3", box / "backups", DATABASE_URL="postgres://x/y")
    assert proc.returncode == 3 and "DATABASE_URL" in proc.stdout
    assert not (box / "backups").exists()


def test_dockerignore_keeps_logs_and_rotated_logs_out_of_the_image():
    lines = (REPO / ".dockerignore").read_text().splitlines()
    assert "logs/" in lines and "*.log.*" in lines


# --------------------------------------------------------------------------
# config validation
# --------------------------------------------------------------------------
@pytest.mark.parametrize("var", ["BACKUP_KEEP_DAILY", "BACKUP_KEEP_WEEKLY"])
def test_non_numeric_retention_env_is_rejected(tmp_path, var):
    box = _scratch_box(tmp_path)
    db = box / "db.sqlite3"
    _make_db(db)

    proc = _run_backup(box, db, box / "backups", **{var: "seven"})

    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert "non-negative integer" in proc.stdout


# --------------------------------------------------------------------------
# [9] a stopped server's WAL-mode source backs up under BOTH binaries
# --------------------------------------------------------------------------
@pytest.mark.parametrize("build_class", ["strict", "permissive"])
def test_backup_of_a_stopped_server_wal_source(build_class, tmp_path):
    """[9] The state a stopped server leaves — WAL mode, -wal
    checkpointed away, no -shm — is the one stock /usr/bin/sqlite3
    (3.51.0) refuses to open read-only (14). backup.sh must still
    back it up, under both binary classes, without touching the
    source. This is the test the pre-fix script went red on under
    the strict build: its single mode=ro open failed there, taking
    the whole backup half of the DR story with it."""
    builds = _sqlites(tmp_path)
    binary = builds.get(build_class)
    if binary is None:
        pytest.skip(f"no {build_class} sqlite3 build on PATH")
    box = _scratch_box(tmp_path / build_class)
    db = box / "db.sqlite3"
    values = _wal_source_without_sidecars(db, rows=25)
    backups = box / "backups"
    before = _sha(db)
    before_sidecars = sorted(p.name for p in box.glob("db.sqlite3*"))

    proc = _run_backup(box, db, backups,
                       PATH=_bin_farm(tmp_path / f"farm-{build_class}",
                                      sqlite3=binary))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    produced = _produced(backups)
    assert len(produced) == 1, f"expected exactly one backup, got {produced}"
    assert _rows(backups / produced[0]) == [(i, v) for i, v in enumerate(values, start=1)]
    assert "verified: PRAGMA integrity_check = ok" in proc.stdout
    # The source is untouched: same bytes, and on the strict build —
    # whose successful path is the immutable retry — no sidecar was
    # added to the source directory either. (A permissive build's
    # plain mode=ro open builds the WAL index itself and may leave
    # empty -wal/-shm sidecars behind; that is the build's own
    # read-only behavior, not a mutation: the bytes are what the
    # assertion above pins.)
    assert _sha(db) == before, "backup.sh mutated the source database"
    if build_class == "strict":
        assert sorted(p.name for p in box.glob("db.sqlite3*")) == before_sidecars, (
            "the strict-build retry added a sidecar to the source directory")


# --------------------------------------------------------------------------
# [10] the python3 fallback, on a host whose python links a strict sqlite
# --------------------------------------------------------------------------
def test_backup_of_a_stopped_server_wal_source_python_fallback(tmp_path):
    """[10] backup.sh's python3 fallback branch, on a host without
    the sqlite3 CLI whose python3 links a sqlite as strict as the
    stock CLI (the macOS system python links 3.51.0): the same (14)
    refusal, the same immutable retry, the same untouched source.
    The pre-fix fallback opened mode=ro only and failed here — this
    branch was live on any host without the CLI."""
    strict_py = _strict_python3(tmp_path)
    if strict_py is None:
        pytest.skip("no strict python3 build (e.g. the macOS system "
                    "python) on PATH")
    box = _scratch_box(tmp_path / "pyfallback")
    db = box / "db.sqlite3"
    values = _wal_source_without_sidecars(db, rows=25)
    backups = box / "backups"
    before = _sha(db)
    before_sidecars = sorted(p.name for p in box.glob("db.sqlite3*"))

    proc = _run_backup(box, db, backups,
                       PATH=_bin_farm(tmp_path / "farm-pyfallback",
                                      drop_sqlite3=True, python3=strict_py))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "falling back to the stdlib python3 path" in proc.stdout, (
        "the python3 fallback branch was not taken")
    produced = _produced(backups)
    assert len(produced) == 1, f"expected exactly one backup, got {produced}"
    assert _rows(backups / produced[0]) == [(i, v) for i, v in enumerate(values, start=1)]
    assert _sha(db) == before, "backup.sh mutated the source database"
    assert sorted(p.name for p in box.glob("db.sqlite3*")) == before_sidecars, (
        "the fallback's retry added a sidecar to the source directory")


# --------------------------------------------------------------------------
# [11] rollback.sh restores a good backup — the positive path
# --------------------------------------------------------------------------
@pytest.mark.parametrize("build_class", ["strict", "permissive"])
def test_rollback_restores_a_good_wal_backup(build_class, tmp_path):
    """[11] The positive path of the DR tool: a byte-perfect backup
    of a WAL-mode database — itself WAL-mode with no sidecars, the
    exact shape that made a mode=ro integrity gate answer (14) on
    stock builds — is verified and restored over the live database,
    exit 0. The old test module asserted only rollback.sh's negative
    path, so the (14) regression in the gate lived entirely in this
    unasserted gap."""
    builds = _sqlites(tmp_path)
    binary = builds.get(build_class)
    if binary is None:
        pytest.skip(f"no {build_class} sqlite3 build on PATH")
    with _answering_app() as app_url:
        box = _scratch_box(tmp_path / build_class)
        live = box / "db.sqlite3"
        _wal_source_without_sidecars(live, rows=3)
        backups = box / "backups"
        farm = _bin_farm(tmp_path / f"farm-{build_class}", sqlite3=binary)

        # The good backup, produced by backup.sh itself under the
        # pinned build, then renamed to a fixed old date so the
        # pre-rollback preserve — which stamps its own backup with
        # the current second — can never collide with it.
        seed = _run_backup(box, live, backups, PATH=farm)
        assert seed.returncode == 0, seed.stdout + seed.stderr
        assert len(_produced(backups)) == 1
        good_rows = _rows(backups / _produced(backups)[0])
        (backups / _produced(backups)[0]).rename(
            backups / "db.2020-01-01-000000Z.sqlite3")
        good = backups / "db.2020-01-01-000000Z.sqlite3"

        proc = _run_rollback(box, live, backups, app_url, path=farm)

        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "integrity_check: ok" in proc.stdout
        assert "restored" in proc.stdout
        assert _sha(live) == _sha(good), "the restore was not byte-faithful"
        assert _rows(live) == good_rows
        # The pre-rollback preserve ran as well (backup.sh inside
        # rollback.sh), against the WAL-mode live database, under
        # the same pinned build.
        assert len(_produced(backups)) == 2, _produced(backups)


# --------------------------------------------------------------------------
# [12] rollback.sh refuses a page-corrupt backup (header intact)
# --------------------------------------------------------------------------
@pytest.mark.parametrize("build_class", ["strict", "permissive"])
def test_rollback_refuses_a_page_corrupt_backup(build_class, tmp_path):
    """[12] Page-level corruption — header intact, pages wrecked —
    is the case that proves the gate's PRAGMA integrity_check
    genuinely reads pages instead of sniffing the header: a
    header-only check would pass this file. The refusal must keep
    the live database byte-identical."""
    builds = _sqlites(tmp_path)
    binary = builds.get(build_class)
    if binary is None:
        pytest.skip(f"no {build_class} sqlite3 build on PATH")
    box = _scratch_box(tmp_path / build_class)
    live = box / "db.sqlite3"
    live_values = _wal_source_without_sidecars(live, rows=3)
    backups = box / "backups"
    farm = _bin_farm(tmp_path / f"farm-{build_class}", sqlite3=binary)

    seed = _run_backup(box, live, backups, PATH=farm)
    assert seed.returncode == 0, seed.stdout + seed.stderr
    (backups / _produced(backups)[0]).rename(
        backups / "db.2020-01-01-000000Z.sqlite3")
    good = backups / "db.2020-01-01-000000Z.sqlite3"
    with good.open("r+b") as fh:      # wreck pages past the header
        fh.seek(4096)
        fh.write(b"\xde\xad\xbe\xef" * 512)
    assert _integrity(good) != "ok", "fixture is broken: the backup still verifies"

    before = _sha(live)
    proc = _run_rollback(box, live, backups, "http://127.0.0.1:1", path=farm)

    assert proc.returncode == 1, (
        f"documented contract is exit 1; got {proc.returncode}\n"
        f"{proc.stdout}{proc.stderr}")
    assert "refusing to overwrite db.sqlite3" in proc.stdout, proc.stdout
    assert "failed integrity_check" in proc.stdout, proc.stdout
    assert _sha(live) == before, "the live database was modified despite the refusal"
    assert _rows(live) == [(i, v) for i, v in enumerate(live_values, start=1)]


# --------------------------------------------------------------------------
# [13] rollback.sh's python3 fallback gate, under a strict python
# --------------------------------------------------------------------------
def test_rollback_python_fallback_restores_a_good_wal_backup(tmp_path):
    """[13] rollback.sh's python3 fallback branch — the gate that
    runs on a host without the sqlite3 CLI — on a python whose
    sqlite is as strict as the stock CLI. The old module required
    the sqlite3 CLI and skipped without it, so this branch was never
    executed at all, and the (14) regression was invisible to it."""
    strict_py = _strict_python3(tmp_path)
    if strict_py is None:
        pytest.skip("no strict python3 build (e.g. the macOS system "
                    "python) on PATH")
    with _answering_app() as app_url:
        box = _scratch_box(tmp_path / "pyfallback")
        live = box / "db.sqlite3"
        _wal_source_without_sidecars(live, rows=3)
        backups = box / "backups"
        farm = _bin_farm(tmp_path / "farm-pyfallback",
                         drop_sqlite3=True, python3=strict_py)

        seed = _run_backup(box, live, backups, PATH=farm)
        assert seed.returncode == 0, seed.stdout + seed.stderr
        assert len(_produced(backups)) == 1
        good_rows = _rows(backups / _produced(backups)[0])
        (backups / _produced(backups)[0]).rename(
            backups / "db.2020-01-01-000000Z.sqlite3")
        good = backups / "db.2020-01-01-000000Z.sqlite3"

        proc = _run_rollback(box, live, backups, app_url, path=farm)

        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "integrity_check: ok" in proc.stdout
        assert _sha(live) == _sha(good)
        assert _rows(live) == good_rows
        assert len(_produced(backups)) == 2, _produced(backups)


# --------------------------------------------------------------------------
# [14] rollback.sh refuses a zero-byte backup — the empty-file guard
# --------------------------------------------------------------------------
@pytest.mark.parametrize("build_class", ["strict", "permissive"])
def test_rollback_refuses_a_zero_byte_backup(build_class, tmp_path):
    """[14] The empty-file guard on rollback.sh's gate. A vanished
    or truncated backup is what an interrupted copy or a full disk
    leaves behind — precisely the situation that sends you to the
    DR tool — and zero bytes verifies `ok` on every binary and both
    modes, because SQLite treats an empty file as a valid empty
    database. Without the guard the gate would let the CLI create
    the missing file, verify that nothing as `ok`, and restore it
    over the live database."""
    builds = _sqlites(tmp_path)
    binary = builds.get(build_class)
    if binary is None:
        pytest.skip(f"no {build_class} sqlite3 build on PATH")
    box = _scratch_box(tmp_path / build_class)
    live = box / "db.sqlite3"
    live_values = _make_db(live, rows=3)
    backups = box / "backups"
    backups.mkdir()
    (backups / "db.2020-01-01-000000Z.sqlite3").write_bytes(b"")

    before = _sha(live)
    proc = _run_rollback(box, live, backups, "http://127.0.0.1:1",
                         path=_bin_farm(tmp_path / f"farm-{build_class}",
                                        sqlite3=binary))

    assert proc.returncode == 1, (
        f"documented contract is exit 1; got {proc.returncode}\n"
        f"{proc.stdout}{proc.stderr}")
    assert "is missing or empty" in proc.stdout, proc.stdout
    assert "refusing to overwrite db.sqlite3" in proc.stdout, proc.stdout
    assert _sha(live) == before, "the live database was modified despite the refusal"
    assert _rows(live) == [(i, v) for i, v in enumerate(live_values, start=1)]


# --------------------------------------------------------------------------
# [15] the WAL-safe scenario, pinned to the strict build
# --------------------------------------------------------------------------
def test_backup_is_wal_safe_and_leaves_the_source_untouched_under_stock_sqlite3(tmp_path):
    """[15] The WAL-safe scenario of
    test_backup_is_wal_safe_and_leaves_the_source_untouched, pinned
    to the strict build: the byte-identity assertion must hold under
    BOTH binaries, not just the permissive one that happens to be
    first on PATH. The fixture leaves 1 row in the main file and 300
    in the -wal with the writer still open, so the plain mode=ro
    open — the path this scenario exercises, because the sidecars
    exist — must capture all 301 rows on the strict build too."""
    builds = _sqlites(tmp_path)
    binary = builds.get("strict")
    if binary is None:
        pytest.skip("no strict sqlite3 build on PATH")
    box = _scratch_box(tmp_path / "strict")
    db = box / "db.sqlite3"
    writer = sqlite3.connect(db)
    try:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0].lower() == "wal"
        writer.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
        writer.execute("INSERT INTO t (v) VALUES ('in-main')")
        writer.commit()
        writer.execute("PRAGMA wal_checkpoint(FULL)")
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.executemany(
            "INSERT INTO t (v) VALUES (?)", [(f"wal-only-{i}",) for i in range(300)])
        writer.commit()
        live_rows = writer.execute("SELECT COUNT(*) FROM t").fetchone()[0]
        assert live_rows == 301, "fixture is broken: unexpected row count"
        assert (box / "db.sqlite3-wal").stat().st_size > 0, (
            "fixture is broken: the WAL is empty, so this test would prove nothing")

        before = {p.name: _sha(p) for p in sorted(box.glob("db.sqlite3*"))}
        before_rows = _rows(db)
        before_fingerprint = _fingerprint(before_rows)

        backups = box / "backups"
        proc = _run_backup(box, db, backups,
                           PATH=_bin_farm(tmp_path / "farm-strict", sqlite3=binary))
        assert proc.returncode == 0, proc.stdout + proc.stderr

        dest = backups / _produced(backups)[0]
        backed_up = _rows(dest)
        assert len(backed_up) == live_rows == 301, (
            f"the online backup API missed WAL-resident commits: it captured "
            f"{len(backed_up)} of {live_rows} rows")
        assert backed_up == before_rows, "the backup is not a faithful copy of the source"

        after_rows = _rows(db)
        assert len(after_rows) == live_rows == 301, (
            f"backup.sh lost rows: the source held {live_rows} before the run and "
            f"{len(after_rows)} after it")
        assert _fingerprint(after_rows) == before_fingerprint, (
            "backup.sh altered what the source holds, not merely how it is laid out")
        assert _integrity(db) == "ok", "the source no longer verifies after the backup"

        # The sharper half: the script opened the source mode=ro, so
        # nothing it does may write the source. db.sqlite3 and its
        # -wal must come out bit-for-bit identical — the only class
        # of assertion that catches the script quietly opening the
        # source read-write. (The -shm is deliberately not compared:
        # a read-only connection rewrites its shared-memory
        # read-marks, and that is not database content.)
        after = {p.name: _sha(p) for p in sorted(box.glob("db.sqlite3*"))}
        for name in ("db.sqlite3", "db.sqlite3-wal"):
            assert after[name] == before[name], f"backup.sh mutated {name}"
        assert sorted(after) == sorted(before), "backup.sh added/removed source sidecars"
    finally:
        writer.close()
