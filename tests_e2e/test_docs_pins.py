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


STALE_COUNT = re.compile(r"(?<![\d,])824 passed")  # the F-13 stale claim, bare "824 passed"


def test_stale_claims_are_gone():
    # Digit-bounded so a real current count like "1824 passed" or "1,824 passed"
    # is not mistaken for the retired bare "824 passed" claim.
    assert not STALE_COUNT.search((ROOT / "AGENTS.md").read_text())
    assert STALE_COUNT.search("824 passed")          # the claim it exists to catch
    assert not STALE_COUNT.search("1824 passed")     # a current count must not trip it
    assert "test_bulk_events" not in (ROOT / "docs" / "release_checklist_v2.md").read_text()
    assert "FIRED" not in (ROOT / "docs" / "postgres_trigger.md").read_text().split("\n")[2].replace("UNFIRED", "")
