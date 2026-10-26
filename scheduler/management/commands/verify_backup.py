"""Phase 4.9/7.3 — prove a backup restores, before you need it.

SQLite: the default (no --backup) snapshots the live database (a consistent
`iterdump` replay — see _snapshot for why not the backup API) into a scratch
file, then verifies it on a direct connection: file opens, `PRAGMA
integrity_check` is ok, `migrate` runs clean against it, and the core tables
answer a COUNT. `--backup <file>` verifies a real backup file instead.

Postgres (7.3): the default pg_dumps the live database in custom format into
a temp file; `--backup <file>` verifies a pg_dump -Fc file instead. Either
way the dump is pg_restore'd (exit-on-error) into a throwaway scratch
database on the same server, the same migrate-parity check runs against it
(consistent history, plan empty at head), and the same probes answer. The
scratch database is dropped in every exit path.

Any failure prints the reason and exits non-zero (the cron alert channel) and
audits `backup_verify_failed`; success audits `backup_verify`.
"""
import os
import shutil
import sqlite3
import subprocess
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from scheduler.models_audit import AuditLog, audit_entry

PROBE_TABLES = (
    ("scheduler_session", "Session"),
    ("scheduler_room", "Room"),
    ("scheduler_timetableversion", "TimetableVersion"),
    ("scheduler_assignment", "Assignment"),
    ("scheduler_auditlog", "AuditLog"),
)


@contextmanager
def _bind_as_default(wrapper):
    """Make alias-based migration ORM calls resolve to the direct wrapper.

    MigrationExecutor accepts a connection object, but MigrationRecorder's
    queryset deliberately calls `.using(connection.alias)`. A direct wrapper
    with alias ``default`` therefore reads/writes Django's live default
    connection unless it is context-locally bound while the executor runs.
    asgiref's connection storage is task/thread-local; restore it unconditionally.
    """
    from django.db import connections

    original = connections["default"]
    connections._connections.default = wrapper
    try:
        yield
    finally:
        connections._connections.default = original


class Command(BaseCommand):
    help = ("Restore-verify a backup into a scratch target: integrity check, "
            "migrate, core-table probes. Non-zero exit on failure (cron alert).")

    def add_arguments(self, parser):
        parser.add_argument("--backup", default="",
                            help="path to a backup file (SQLite file, or pg_dump "
                                 "-Fc on Postgres); default snapshots the live DB")
        parser.add_argument("--pg-scratch-prefix", default="sched_verify_",
                            help="Postgres only: scratch database name prefix")

    def handle(self, *args, **opts):
        engine = settings.DATABASES["default"]["ENGINE"]
        if engine.endswith("postgresql"):
            flow = self._flow_pg
        elif engine.endswith("sqlite3"):
            flow = self._flow_sqlite
        else:
            raise CommandError(
                f"verify_backup supports SQLite and Postgres (default engine is {engine})")
        tmp = tempfile.TemporaryDirectory(prefix="sched-restore-")
        try:
            label, result = flow(tmp, opts)
            AuditLog.objects.create(**audit_entry(
                actor="verify_backup", action="backup_verify", entity="Database",
                entity_id=label[:64],
                note=f"restore ok, migrate ok, probes {result['probes']} tables"))
            self.stdout.write(self.style.SUCCESS(
                f"RESTORE OK ({label}): restore ok, migrate ok, "
                + ", ".join(f"{name}={count}" for name, count in result["counts"].items())))
        except Exception as exc:
            # Corrupt backup files and filesystem/subprocess failures raise
            # backend/OS errors, not CommandError. They are still verification
            # failures and must follow the same audited, non-zero CLI path.
            try:
                AuditLog.objects.create(**audit_entry(
                    actor="verify_backup", action="backup_verify_failed", entity="Database",
                    entity_id=(opts["backup"] or "live snapshot")[:64],
                    note=f"restore verification failed: {str(exc)[:180]}"))
            except Exception:
                pass  # the original backup failure remains the actionable error
            if isinstance(exc, CommandError):
                raise
            raise CommandError(f"restore verification failed: {exc}") from exc
        finally:
            tmp.cleanup()

    # --- shared migration-parity check (both engines) -------------------------

    def _migrate_parity(self, wrapper) -> None:
        """What `manage.py migrate` does, minus signals, against a restored
        copy: bring it to head (a no-op when current; catches a backup taken
        mid-deploy because pending migrations apply or fail here)."""
        from django.db.migrations.executor import MigrationExecutor

        with _bind_as_default(wrapper):
            executor = MigrationExecutor(wrapper)
            # The same first step the real migrate runs: a backup that claims
            # a migration while its dependency is unapplied (a hole left by a
            # crash or hand repair) makes `manage.py migrate` refuse with
            # InconsistentMigrationHistory — and makes the forwards plan
            # silently empty, which would otherwise report "migrate ok" for an
            # unrestorable file.
            executor.loader.check_consistent_history(wrapper)
            targets = executor.loader.graph.leaf_nodes()
            if executor.migration_plan(targets):
                executor.migrate(targets)
            # The executor's loader is a pre-migrate snapshot; rebuild it
            # before asserting the restored copy is now at head.
            if MigrationExecutor(wrapper).migration_plan(targets):
                raise RuntimeError("migration plan is still non-empty after migrate")

    def _probe_counts(self, wrapper) -> dict:
        counts = {}
        with wrapper.cursor() as cursor:
            for table, name in PROBE_TABLES:
                try:
                    cursor.execute(f"SELECT COUNT(*) FROM {table}")  # noqa: S608 — fixed names
                    counts[name] = cursor.fetchone()[0]
                except Exception as exc:  # noqa: BLE001 — a missing table is the finding
                    raise CommandError(f"probe on {table} failed: {exc}") from None
        return counts

    # --- SQLite ---------------------------------------------------------------

    def _flow_sqlite(self, tmp, opts):
        if not settings.DATABASES["default"].get("NAME"):
            raise CommandError("SQLite database has no NAME configured")
        scratch = Path(tmp.name) / "scratch.sqlite3"
        if opts["backup"]:
            source = Path(opts["backup"])
            if not source.exists():
                raise CommandError(f"backup file not found: {source}")
            if not source.is_file():
                raise CommandError(f"backup path is not a regular file: {source}")
            shutil.copyfile(source, scratch)
            label = str(source)
        else:
            self._snapshot(scratch)
            label = "live snapshot (consistent SQL dump)"
        return label, self._verify_sqlite(scratch)

    def _snapshot(self, dest: Path) -> None:
        from django.db import connection, transaction
        connection.ensure_connection()
        source = connection.connection  # the raw sqlite3.Connection
        # A consistent SQL dump replayed into the scratch file — not the
        # sqlite3 backup API: its lock-retry loop never returns when the
        # source is an in-memory DB inside an open transaction (the exact
        # state the test suite runs in). iterdump reads one consistent
        # snapshot and stays sub-second at pilot scale.
        # `iterdump()` runs several SELECTs. Without an explicit transaction,
        # autocommit can let those SELECTs observe different concurrent commits.
        # The atomic block establishes one SQLite snapshot; inside pytest's
        # outer transaction it becomes a savepoint and keeps the uncommitted
        # in-memory test state visible without ever committing it.
        with transaction.atomic():
            dump = "\n".join(source.iterdump())
        out = sqlite3.connect(str(dest))
        try:
            out.executescript(dump)
            out.commit()
        finally:
            out.close()

    def _verify_sqlite(self, scratch: Path) -> dict:
        # A direct sqlite3 backend wrapper, with no permanent scratch alias in
        # settings. The executor is context-bound below because its recorder
        # resolves ORM calls by alias even when handed a connection object.
        from django.db.backends.sqlite3.base import DatabaseWrapper

        # Keep the wrapper's default alias: migration operations ask routers and
        # schema editors about `connection.alias`, and project routers know the
        # configured default alias only. It is constructed directly and bound
        # context-locally only for the executor call below.
        wrapper = DatabaseWrapper({**settings.DATABASES["default"], "NAME": str(scratch)})
        try:
            wrapper.ensure_connection()
            with wrapper.cursor() as cursor:
                cursor.execute("PRAGMA integrity_check")
                verdict = cursor.fetchone()[0]
            if verdict != "ok":
                raise CommandError(f"integrity_check says {verdict!r} — the copy is corrupt")
            # Do not let an empty SQLite file pass merely because migrations can
            # manufacture a fresh schema. A backup must already contain the
            # application's durable core before we test forward migration.
            required = {"django_migrations", *(table for table, _ in PROBE_TABLES)}
            with wrapper.cursor() as cursor:
                cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
                present = {row[0] for row in cursor.fetchall()}
            missing = sorted(required - present)
            if missing:
                raise CommandError("backup is missing required table(s): " + ", ".join(missing))
            try:
                self._migrate_parity(wrapper)
            except Exception as exc:  # noqa: BLE001 — any migrate failure is the finding
                raise CommandError(f"migrate against the restored copy failed: {exc}") from None
            return {"probes": len(PROBE_TABLES), "counts": self._probe_counts(wrapper)}
        finally:
            wrapper.close()

    # --- Postgres (7.3) ---------------------------------------------------------

    def _pg_env(self, db: dict) -> dict:
        """Subprocess env carrying the target server's credentials. pg_dump et
        al. read them from PG* vars, so the password never lands in argv."""
        env = dict(os.environ)
        env["PGHOST"] = db.get("HOST") or ""
        env["PGPORT"] = str(db.get("PORT") or "")
        env["PGUSER"] = db.get("USER") or ""
        if db.get("PASSWORD"):
            env["PGPASSWORD"] = db["PASSWORD"]
        return env

    def _pg_run(self, cmd: list, env: dict, what: str) -> None:
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
        if proc.returncode != 0:
            # RuntimeError, not CommandError: a subprocess failure is a
            # verification finding, so handle() wraps it into the audited
            # "restore verification failed" path instead of passing it through
            # as a pre-flight usage error.
            raise RuntimeError(f"{what} failed: {proc.stderr.strip()[:200]}")

    def _flow_pg(self, tmp, opts):
        from django.db import connections

        db = dict(connections["default"].settings_dict)  # honours the test runner's DB override
        env = self._pg_env(db)
        if opts["backup"]:
            source = Path(opts["backup"])
            if not source.exists():
                raise CommandError(f"backup file not found: {source}")
            if not source.is_file():
                raise CommandError(f"backup path is not a regular file: {source}")
            dump = source
            label = str(source)
        else:
            dump = Path(tmp.name) / "live.dump"
            self._snapshot_pg(dump, db, env)
            label = "live snapshot (pg_dump -Fc)"
        # A unique scratch per run: two verifiers never collide, and nothing
        # pre-existing can be mistaken for the restored copy.
        scratch = f"{opts['pg_scratch_prefix']}{uuid.uuid4().hex[:8]}"
        return label, self._verify_pg(dump, scratch, db, env)

    def _snapshot_pg(self, dest: Path, db: dict | None = None, env: dict | None = None) -> None:
        """pg_dump the live database in custom format. Also the drill's backup
        writer (scripts/backup.sh calls this via `manage.py` on Postgres)."""
        from django.db import connections

        db = dict(db or connections["default"].settings_dict)
        env = env or self._pg_env(db)
        cmd = ["pg_dump", "--dbname", db["NAME"], "--format", "custom",
               "--file", str(dest)]
        self._pg_run(cmd, env, "pg_dump")

    def _verify_pg(self, dump: Path, scratch: str, db: dict, env: dict) -> dict:
        from django.db.backends.postgresql.base import DatabaseWrapper

        # template0: an empty DB guaranteed free of test artifacts in template1.
        self._pg_run(["createdb", "--template", "template0", scratch], env, "createdb")
        try:
            # exit-on-error: a truncated or corrupt dump aborts the restore
            # instead of yielding a half-populated scratch that probes might pass.
            self._pg_run(["pg_restore", "--no-owner", "--exit-on-error",
                          "--dbname", scratch, str(dump)], env, "pg_restore")
            # Direct wrapper, not a runtime settings alias: the test runner
            # forbids those, and the migration recorder is alias-bound (see
            # _bind_as_default).
            wrapper = DatabaseWrapper({**db, "NAME": scratch})
            try:
                wrapper.ensure_connection()
                try:
                    self._migrate_parity(wrapper)
                except Exception as exc:  # noqa: BLE001 — any migrate failure is the finding
                    raise CommandError(f"migrate against the restored copy failed: {exc}") from None
                return {"probes": len(PROBE_TABLES), "counts": self._probe_counts(wrapper)}
            finally:
                wrapper.close()
        finally:
            # Every exit path drops the scratch; --if-exists keeps an already-
            # dead scratch from masking the original failure.
            try:
                self._pg_run(["dropdb", "--if-exists", scratch], env, "dropdb")
            except RuntimeError:
                pass  # the restore/probe failure remains the actionable error
