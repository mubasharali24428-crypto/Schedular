"""Phase 4.9 — prove a backup restores, before you need it (gates Phase 5).

The default (no --backup) snapshots the live SQLite database (a consistent
`iterdump` replay — see _snapshot for why not the backup API) into a scratch
file, then verifies it on a scratch connection alias: file opens,
`PRAGMA integrity_check` is ok, `migrate` runs clean against it, and the core
tables answer a COUNT.

`--backup <file>` verifies a real backup file instead (dump from cron/db dump).

Any failure prints the reason and exits non-zero (the cron alert channel) and
audits `backup_verify_failed`; success audits `backup_verify`. Postgres (Phase 5)
gets its own pg_restore-based check — this refuses loudly on non-SQLite engines
rather than pretending.
"""
import sqlite3
import shutil
import tempfile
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
    help = ("Restore-verify a SQLite backup into a scratch alias: integrity check, "
            "migrate, core-table probes. Non-zero exit on failure (cron alert).")

    def add_arguments(self, parser):
        parser.add_argument("--backup", default="",
                            help="path to a backup .sqlite3 file; default snapshots the live DB")

    def handle(self, *args, **opts):
        engine = settings.DATABASES["default"]["ENGINE"]
        if not engine.endswith("sqlite3"):
            raise CommandError(
                f"verify_backup is SQLite-only (default engine is {engine}); "
                "Phase 5 adds the pg_restore path")
        tmp = tempfile.TemporaryDirectory(prefix="sched-restore-")
        try:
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
            result = self._verify(scratch)
            AuditLog.objects.create(**audit_entry(
                actor="verify_backup", action="backup_verify", entity="Database",
                entity_id=label[:64],
                note=f"integrity ok, migrate ok, probes {result['probes']} tables"))
            self.stdout.write(self.style.SUCCESS(
                f"RESTORE OK ({label}): integrity ok, migrate ok, "
                + ", ".join(f"{name}={count}" for name, count in result["counts"].items())))
        except Exception as exc:
            # Corrupt SQLite files and filesystem failures raise backend/OS
            # exceptions, not CommandError. They are still verification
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

    def _verify(self, scratch: Path) -> dict:
        # A direct sqlite3 backend wrapper, with no permanent scratch alias in
        # settings. The executor is context-bound below because its recorder
        # resolves ORM calls by alias even when handed a connection object.
        from django.db.backends.sqlite3.base import DatabaseWrapper
        from django.db.migrations.executor import MigrationExecutor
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
                # What `manage.py migrate` does, minus signals: bring the copy
                # to head (a no-op when the backup is current; catches a backup
                # taken mid-deploy because pending migrations apply or fail here).
                with _bind_as_default(wrapper):
                    executor = MigrationExecutor(wrapper)
                    targets = executor.loader.graph.leaf_nodes()
                    if executor.migration_plan(targets):
                        executor.migrate(targets)
                    # The executor's loader is a pre-migrate snapshot; rebuild
                    # it before asserting the restored file is now at head.
                    if MigrationExecutor(wrapper).migration_plan(targets):
                        raise RuntimeError("migration plan is still non-empty after migrate")
            except Exception as exc:  # noqa: BLE001 — any migrate failure is the finding
                raise CommandError(f"migrate against the restored copy failed: {exc}") from None
            counts = {}
            with wrapper.cursor() as cursor:
                for table, name in PROBE_TABLES:
                    try:
                        cursor.execute(f"SELECT COUNT(*) FROM {table}")  # noqa: S608 — fixed names
                        counts[name] = cursor.fetchone()[0]
                    except Exception as exc:  # noqa: BLE001 — a missing table is the finding
                        raise CommandError(f"probe on {table} failed: {exc}") from None
            return {"probes": len(PROBE_TABLES), "counts": counts}
        finally:
            wrapper.close()
