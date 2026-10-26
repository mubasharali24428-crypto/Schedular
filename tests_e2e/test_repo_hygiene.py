"""R4.4 -- the migration graph keeps one leaf, and the repo root holds no stray one-off files."""
import subprocess
from pathlib import Path

from django.db.migrations.loader import MigrationLoader

ROOT = Path(__file__).resolve().parent.parent
ROOT_FILES = {  # every tracked file at the repo root, on purpose
    ".dockerignore", ".env.example", ".gitignore", "AGENTS.md", "CTO_RULES.md", "Dockerfile", "LICENSE",
    "Prompt1.md", "README.md", "SECURITY.md", "CHANGELOG.md", "conftest.py", "docker-compose.yml",
    "manage.py", "pyproject.toml", "requirements-dev.txt", "requirements-lock.txt", "requirements.txt",
}


def test_migration_graph_has_a_single_leaf():
    loader = MigrationLoader(None, ignore_no_migrations=True)
    leaves = loader.graph.leaf_nodes("scheduler")
    assert len(leaves) == 1, leaves
    assert not loader.detect_conflicts()


def test_no_stray_files_at_the_repo_root():
    tracked = subprocess.run(["git", "ls-files", "-z", "--", ":!*/*"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout.split("\0")
    assert {f for f in tracked if f} <= ROOT_FILES
