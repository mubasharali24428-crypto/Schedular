"""R3.2 -- import boundaries for solver/, ai/ and export/ (F-17).

`solver/` is pure dicts: it imports none of Django, scheduler, ai or export. `ai/` and `export/`
are Django-free too, except the modules listed in ALLOWED, each with the packages it may use.
Adding a forbidden import fails this test; widening ALLOWED is a deliberate, reviewed edit.
Function-level imports count (that is where most of these live).
"""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
GUARDED = ("django", "scheduler", "solver", "ai", "export")

ALLOWED = {
    "ai/advanced_scheduling.py": {"django", "scheduler", "solver"},
    "ai/assistant_api.py": {"django", "solver"},
    "ai/demo.py": {"solver"},
    "ai/errors.py": {"django", "scheduler"},   # request_id for the error envelope
    "ai/proposal_manager.py": {"django"},      # owns the Proposal model
    "ai/tool_executor.py": {"django", "scheduler"},  # user lookup for the usage log
    "export/audit_retention.py": {"django"},
    "export/weekly_email.py": {"django"},
}


def forbidden_imports(source: str, package: str, allowed: set) -> set:
    """Guarded top-level packages imported by `source` that are neither its own nor allowed."""
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return (found & set(GUARDED)) - {package} - allowed


def test_the_tree_respects_the_boundaries():
    offenders = {}
    for package in ("solver", "ai", "export"):
        for path in sorted((ROOT / package).glob("*.py")):
            if path.name.startswith("test_"):
                continue
            rel = f"{package}/{path.name}"
            bad = forbidden_imports(path.read_text(), package, ALLOWED.get(rel, set()))
            if bad:
                offenders[rel] = sorted(bad)
    assert not offenders, offenders


def test_the_lint_catches_a_new_forbidden_import():
    assert forbidden_imports("def f():\n    from django.db import models\n", "solver", set()) == {"django"}
    assert forbidden_imports("import scheduler.models\n", "ai", set()) == {"scheduler"}
    assert forbidden_imports("from ai import tools\n", "solver", set()) == {"ai"}
    assert forbidden_imports("from django.db import models\n", "ai", {"django"}) == set()
    assert forbidden_imports("from solver import x\nimport json\n", "solver", set()) == set()


def test_allow_list_has_no_stale_entries():
    for rel in ALLOWED:
        assert (ROOT / rel).is_file(), rel
