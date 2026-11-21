"""Phase 7 — finish the move: Postgres end-to-end + ops catch-up.

7.1 model registration completeness, 7.3 Postgres backup verification,
7.5 engine-delta bench recording.
"""
from __future__ import annotations

import io
import json
import subprocess
import uuid

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from scheduler import models  # noqa: F401 — the app-load import under test

pytestmark = pytest.mark.django_db


def test_every_existing_table_has_a_registered_model():
    """The Postgres test-runner flush truncates exactly django_table_names() —
    a table that exists but whose model module was never imported (ApiToken,
    Proposal) leaves a live FK into a truncated table and kills teardown with
    FeatureNotSupported. SQLite's per-table DELETE masked this for years."""
    existing = set(connection.introspection.table_names())
    registered = set(connection.introspection.django_table_names(only_existing=True))
    orphans = sorted(
        t for t in existing
        if (t.startswith("scheduler_") or t.startswith("auth_") or t.startswith("django_"))
        and t not in registered
        and not t.startswith("django_migrations")
    )
    assert orphans == [], (
        "tables exist without a registered managed model — import their "
        f"modules from scheduler/models.py: {orphans}")


def test_api_token_and_proposal_are_registered_upfront():
    from django.apps import apps

    from ai.proposal_manager import Proposal
    from scheduler.models_token import ApiToken

    assert apps.get_model("scheduler", "ApiToken") is ApiToken
    assert apps.get_model("scheduler", "Proposal") is Proposal


# --- 7.3: Postgres backup verification -------------------------------------------

def _has_pg_tools() -> bool:
    return all(subprocess.run(["which", tool], capture_output=True).returncode == 0
               for tool in ("pg_dump", "pg_restore", "createdb", "dropdb"))


pg_only = pytest.mark.skipif(
    connection.vendor != "postgresql" or not _has_pg_tools(),
    reason="7.3 needs a Postgres default DB and local pg_dump/pg_restore/createdb")


@pytest.fixture
def scratch_prefix():
    return f"sched_p7test_{uuid.uuid4().hex[:8]}"


@pg_only
def test_verify_backup_pg_snapshots_and_restores_live_db(scratch_prefix):
    out = io.StringIO()
    call_command("verify_backup", "--pg-scratch-prefix", scratch_prefix, stdout=out)
    assert "RESTORE OK" in out.getvalue()


@pg_only
def test_verify_backup_pg_accepts_a_dump_file(tmp_path, scratch_prefix):
    from scheduler.management.commands.verify_backup import Command

    dump = tmp_path / "backup.dump"
    Command()._snapshot_pg(dump)
    out = io.StringIO()
    call_command("verify_backup", "--backup", str(dump),
                 "--pg-scratch-prefix", scratch_prefix, stdout=out)
    assert "RESTORE OK" in out.getvalue()


@pg_only
def test_verify_backup_pg_refuses_a_garbage_dump(tmp_path, scratch_prefix):
    bad = tmp_path / "bad.dump"
    bad.write_bytes(b"not a pg_dump file")
    with pytest.raises(CommandError, match="restore verification failed"):
        call_command("verify_backup", "--backup", str(bad),
                     "--pg-scratch-prefix", scratch_prefix)


# --- 7.5: engine-delta bench recording --------------------------------------------

def test_bench_engine_deltas_records_both_engines(tmp_path, monkeypatch):
    """The 5.6 default flip is gated on 'bench deltas green' — the bench must
    actually record per-engine placed/conflicts numbers to argue that."""
    import scheduler.bench_engines as bench

    world = {"placed": {"heuristic": 9, "cpsat": 10},
             "conflicts": {"heuristic": 1, "cpsat": 0}}

    def fake_run(request, engine):
        return {"engine": engine, "placed": world["placed"][engine],
                "conflicts": world["conflicts"][engine], "score": 0,
                "wall_s": 0.1}

    monkeypatch.setattr(bench, "_run_engine_once", fake_run)
    # 8.1: the hints evidence run is a separate seam — the fake summaries above
    # carry no assignment rows to seed hints from.
    monkeypatch.setattr(bench, "_hint_row",
                        lambda request, heuristic: {"engine": "cpsat", "placed": 10,
                                                    "conflicts": 0, "score": 0,
                                                    "wall_s": 0.1,
                                                    "wall_vs_cpsat_s": None})
    run = bench.record_engine_deltas(
        cases=[("fake-case", {"sessions": [1, 2, 3]})], out_dir=tmp_path)
    assert run["all_green"] is True
    row = run["cases"][0]
    assert row["cpsat_better"] is True
    assert row["deltas"]["placed"] == 1
    assert row["hints_green"] is True
    history = json.loads((tmp_path / "engine-deltas-latest.json").read_text())
    assert history["cases"][0]["engines"]["cpsat"]["placed"] == 10
    assert (tmp_path / "engine-deltas.jsonl").read_text().count("\n") == 1


def test_bench_engine_deltas_flags_a_cpsat_regression(tmp_path, monkeypatch):
    import scheduler.bench_engines as bench

    def fake_run(request, engine):
        placed = {"heuristic": 10, "cpsat": 9}[engine]
        return {"engine": engine, "placed": placed, "conflicts": 0, "score": 0,
                "wall_s": 0.1}

    monkeypatch.setattr(bench, "_run_engine_once", fake_run)
    monkeypatch.setattr(bench, "_hint_row",
                        lambda request, heuristic: {"engine": "cpsat", "placed": 9,
                                                    "conflicts": 0, "score": 0,
                                                    "wall_s": 0.1,
                                                    "wall_vs_cpsat_s": None})
    run = bench.record_engine_deltas(
        cases=[("regressing", {"sessions": [1]})], out_dir=tmp_path)
    assert run["all_green"] is False
    assert run["cases"][0]["cpsat_better"] is False
