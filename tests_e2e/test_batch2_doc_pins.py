"""Batch 2 docs: the backup-remote template and the go/no-go evidence binder cite only
things that exist, and the template ships placeholders, never a real target."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "docs" / "ops" / "BACKUP_REMOTE.template"
EVIDENCE = ROOT / "docs" / "go_nogo_v2_EVIDENCE.md"
CITED = re.compile(r"`((?:[\w.-]+/)*[\w.-]+\.(?:py|md|sh|yml|template|csv))(?:::(\w+))?`")


def test_backup_remote_template_is_placeholders_only():
    text = TEMPLATE.read_text()
    assigned = [line for line in text.splitlines() if re.match(r"\s*BACKUP_REMOTE=", line)]
    assert not assigned, f"real BACKUP_REMOTE value must not be committed: {assigned}"
    assert "BACKUP-HOST" in text  # the placeholder, not a hostname
    for pointer in ("docs/backups.md", "docs/dr_runbook.md", "scripts/backup.sh"):
        assert pointer in text or pointer.split("/")[-1] in text
        assert (ROOT / pointer).exists(), pointer


def test_evidence_binder_citations_resolve():
    found = CITED.findall(EVIDENCE.read_text())
    assert len(found) >= 10
    for path, func in found:
        target = ROOT / path
        if not target.exists():  # bare test filenames are cited without their directory
            matches = list(ROOT.glob(f"**/{path}"))
            assert matches, f"{EVIDENCE.name}: {path} does not exist"
            target = matches[0]
        if func:
            assert f"def {func}(" in target.read_text(), f"{path}::{func}"


def test_evidence_binder_signs_nothing():
    text = EVIDENCE.read_text()
    assert "UNSIGNED" in text and "NO-GO" in text
    assert "PROVEN LIVE" not in text
