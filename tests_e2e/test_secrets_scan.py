"""A5 P70 — secrets scan: verify no credentials in tracked files.

Scans Python source files and config templates for obvious credential patterns.
This is a fast, static check that complements `pip-audit` and the secrets doc.
Does NOT scan .env files (those are gitignored); only scans tracked code.
"""

import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Patterns that indicate a leaked secret (case-insensitive)
SECRET_PATTERNS = [
    # API keys
    (re.compile(r'sk-[a-zA-Z0-9_-]{48,}'), "OpenAI-style key"),
    (re.compile(r'AKIA[0-9A-Z]{16}'), "AWS access key"),
    (re.compile(r'gh[pousr]_[A-Za-z0-9_-]{36,}'), "GitHub token"),
    (re.compile(r'eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+'), "JWT token"),
]

# File extensions to scan
SCAN_EXTENSIONS = {".py", ".txt", ".json", ".yml", ".yaml", ".cfg", ".ini", ".toml", ".md", ".sh"}

# Directories to skip
SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", ".husky"}


def test_no_secrets_in_source_files():
    """No tracked source file should contain credential patterns."""
    violations = []

    for root, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]

        for filename in files:
            ext = os.path.splitext(filename)[1].lower()
            if ext not in SCAN_EXTENSIONS:
                continue

            filepath = Path(root) / filename
            if ".env" in filename:
                continue  # .env files are intentionally secret

            try:
                content = filepath.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue

            for pattern, name in SECRET_PATTERNS:
                matches = pattern.findall(content)
                if matches:
                    violations.append({
                        "file": str(filepath.relative_to(ROOT)),
                        "pattern": name,
                        "match_count": len(matches),
                    })

    assert not violations, (
        "Potential secrets found in source files:\n" +
        "\n".join(f"  {v['file']}: {v['pattern']} ({v['match_count']} matches)"
                  for v in violations)
    )


def test_env_example_has_no_real_secrets():
    """.env.example should not contain real values."""
    env_example = ROOT / ".env.example"
    if not env_example.is_file():
        pytest.skip(".env.example not found")

    content = env_example.read_text()
    real_patterns = [
        (r'sk-[a-zA-Z0-9]{40}', "OpenAI key"),
        (r'AKIA[0-9A-Z]{16}', "AWS key"),
        (r'ghp_[A-Za-z0-9]{36}', "GitHub token"),
    ]

    for pattern, name in real_patterns:
        if re.search(pattern, content):
            pytest.fail(f"Real {name} found in .env.example")


def test_dockerfile_no_hardcoded_secrets():
    """Dockerfile should not bake secrets into image layers."""
    dockerfile = ROOT / "Dockerfile"
    if not dockerfile.is_file():
        pytest.skip("Dockerfile not found")

    content = dockerfile.read_text()
    # The build-stage key is explicitly a fake constant — verify it's not real
    real_patterns = [
        (r'sk-[a-zA-Z0-9]{40}', "OpenAI key"),
        (r'AKIA[0-9A-Z]{16}', "AWS key"),
    ]

    for pattern, name in real_patterns:
        if re.search(pattern, content):
            pytest.fail(f"Real {name} found in Dockerfile")
