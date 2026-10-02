"""P70 (A5) — secrets doc pins: inventory covers .env.example, no secret values.

READ-ONLY: parses .env.example + docs/secrets.md and greps for the scaffold
key string; never touches scheduler/, solver/, templates/, ai/, export/, config/.
"""
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOC = REPO / "docs" / "secrets.md"
ENV_EXAMPLE = REPO / ".env.example"

SECRET_VARS = ["DJANGO_SECRET_KEY", "SCHED_API_TOKEN", "SCHED_WEBHOOK_SECRET"]
SCAFFOLD_KEY = "django-insecure-scaffold-only-change-me"


def _env_example_keys():
    keys = set()
    for line in ENV_EXAMPLE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        keys.add(line.split("=", 1)[0])
    return keys


def test_doc_exists():
    assert DOC.exists()


def test_every_env_example_var_is_documented():
    doc = DOC.read_text()
    missing = [k for k in sorted(_env_example_keys()) if k not in doc]
    assert missing == []


def test_secret_inventory_lists_all_secret_vars():
    doc = DOC.read_text()
    for var in SECRET_VARS:
        assert var in doc


def test_doc_states_env_never_committed():
    doc = DOC.read_text().lower()
    assert "never commit" in doc
    assert ".env" in doc


def test_no_scaffold_key_in_docs_or_tests():
    for path in sorted(REPO.glob("docs/**/*.md")) + sorted(REPO.glob("tests_e2e/**/*.py")):
        if path.resolve() == Path(__file__).resolve():
            continue
        assert SCAFFOLD_KEY not in path.read_text(), path


def test_scaffold_key_only_in_config_and_scheduler():
    hits = []
    for path in REPO.rglob("*"):
        if not path.is_file() or ".git" in path.parts or "__pycache__" in path.parts:
            continue
        if path.resolve() == Path(__file__).resolve():
            continue
        try:
            if SCAFFOLD_KEY in path.read_text():
                hits.append(str(path.relative_to(REPO)))
        except (UnicodeDecodeError, OSError):
            pass
    assert hits, "scaffold fallback key vanished from the codebase"
    assert all(h.startswith(("config/", "scheduler/")) for h in hits), hits
