"""P62 (A5) — MOCK-label disclaimer audit: SURFACES ONLY, presence assertions.

Locked rule under test: lab windows prefilled = MOCK ONLY, always labeled,
runtime-editable, never hardcoded times, never treated as official.
A missing disclaimer is a FAILING assertion + a row in
docs/mock_audit_report.md for the owning lane — this file fixes nothing
outside A5 files (never touches scheduler/, solver/, templates/, ai/,
export/, config/).
"""
from pathlib import Path

from ai.prompts import prompt_pack  # read-only: asserts pack text carries MOCK

REPO = Path(__file__).resolve().parents[1]


def _read(rel):
    return (REPO / rel).read_text()


def test_ui_sidebar_mock_badge():
    assert "MOCK" in _read("templates/base.html")


def test_ui_window_editor_mock_badge():
    assert "MOCK" in _read("templates/windows.html")


def test_ui_import_preview_mock_mention():
    page = _read("templates/import.html") + _read("templates/partials/import_result.html")
    assert "MOCK" in page  # fixed P62 (A0): import page carries the note


def test_export_page_mock_note():
    page = _read("templates/export.html") + _read("templates/partials/export_output.html")
    assert "MOCK" in page.replace("badge-mock", "")  # fixed P62 (A0): export page carries the note


def test_export_bytes_stay_machine_clean_by_design():
    # P62 A0 decision: machine bytes carry NO human disclaimers (frozen P55
    # shapes; a CSV comment line would break parsers). Humans are covered by
    # the export page note + docs. This pins the decision: bytes change only
    # deliberately, with a contract note.
    #
    # Derived from the directory, not a hand-written file list: the 2026-10-26
    # audit found stored XSS in `export/enhanced.py`, and this pin did not cover
    # that module — a hand-written list silently stops covering new files. Same
    # lesson as the view guard-scan in test_writer_role_at_the_view.py.
    modules = sorted((REPO / "export").glob("*.py"))
    assert modules, "export/ holds no modules — this pin would pass vacuously"
    assert {p.name for p in modules} >= {"build.py", "formats.py", "enhanced.py", "weekly_email.py"}
    code = "".join(p.read_text() for p in modules)
    assert "mock" not in code.lower()
    page = _read("templates/export.html")
    assert "MOCK" in page.replace("badge-mock", "")


def test_assistant_prompt_pack_mock():
    pack = prompt_pack()
    assert any("MOCK" in text for text in pack["prompts"].values())


def test_docs_state_mock_data_only():
    docs = " ".join(p.read_text() for p in (REPO / "docs").glob("*.md"))
    assert "MOCK" in docs and "never treat as official" in docs


def test_p55_contract_states_mock_data_only():
    assert "MOCK" in _read("docs/integration_contract.md")  # fixed P62 (A0): provenance note added
