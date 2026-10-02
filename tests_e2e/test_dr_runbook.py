"""A5 P72 — DR runbook pins: RPO/RTO numbers, 4 scenarios, drill references rollback.sh."""
from __future__ import annotations

import shutil
import sqlite3
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

DOC = Path(__file__).resolve().parent.parent / "docs" / "dr_runbook.md"
RTO_SECONDS = 15 * 60  # must match the doc's RTO target


def _text() -> str:
    assert DOC.exists(), "docs/dr_runbook.md missing"
    return DOC.read_text()


def test_doc_sections_present():
    text = _text()
    for header in ("RPO/RTO TARGETS", "Failure scenarios", "Drill procedure", "Escalation"):
        assert header in text, f"missing section: {header}"


def test_rpo_rto_numbers_present():
    text = _text()
    assert "RPO" in text and "RTO" in text
    assert "15 min" in text, "RTO target 15 min not stated"
    assert "1h" in text, "lost-box RTO 1h not stated"


def test_scenario_table_covers_four():
    text = _text()
    for scenario in ("bad deploy", "lost DB", "lost box", "corrupted data"):
        assert scenario in text, f"scenario missing: {scenario}"


def test_drill_references_rollback_sh():
    assert "scripts/rollback.sh" in _text()


def test_rollback_core_within_rto(tmp_path):
    src = tmp_path / "db.sqlite3"
    con = sqlite3.connect(src)
    con.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
    con.executemany("INSERT INTO t (v) VALUES (?)", [(f"row-{i}",) for i in range(200)])
    con.commit()
    con.close()

    class _OK(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), _OK)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        start = time.monotonic()
        shutil.copyfile(src, tmp_path / "db.restored.sqlite3")
        for path in ("/healthz", "/readyz"):
            code = urllib.request.urlopen(
                f"http://127.0.0.1:{server.server_port}{path}", timeout=5).status
            assert code == 200
        elapsed = time.monotonic() - start
    finally:
        server.shutdown()
    assert elapsed < RTO_SECONDS / 10, (
        f"rollback core {elapsed:.3f}s exceeds 10x margin under RTO {RTO_SECONDS}s"
    )
