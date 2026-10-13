"""R4.3 -- the new security/ADR docs only cite things that exist, and known-stale claims stay gone."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = [ROOT / "SECURITY.md", ROOT / "CHANGELOG.md", *sorted((ROOT / "docs" / "adr").glob("*.md"))]
PATH = re.compile(r"`((?:[\w.-]+/)*[\w.-]+\.(?:py|md|sh|yml))(?:::(\w+))?`")


def test_cited_paths_and_test_ids_resolve():
    assert len(DOCS) >= 7
    for doc in DOCS:
        for path, test_id in PATH.findall(doc.read_text()):
            target = ROOT / path
            if not target.exists():  # a bare glob/name like `git log` is not a path; globs are skipped
                assert "*" in path, f"{doc.name}: {path} does not exist"
                continue
            if test_id:
                assert f"def {test_id}(" in target.read_text(), f"{doc.name}: {path}::{test_id}"


def test_stale_claims_are_gone():
    assert "824 passed" not in (ROOT / "AGENTS.md").read_text()
    assert "test_bulk_events" not in (ROOT / "docs" / "release_checklist_v2.md").read_text()
    assert "FIRED" not in (ROOT / "docs" / "postgres_trigger.md").read_text().split("\n")[2].replace("UNFIRED", "")
