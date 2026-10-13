"""R0.3 -- every third-party package the runtime imports is declared.

scheduler/crypto.py imports `cryptography` inside a function, and the Docker image installs
requirements-lock.txt only. For days `cryptography` was installed on the dev machine but
declared nowhere, so the image -- and any CI that installs the requirement files -- could not
store a provider key: 49 of 154 credential tests failed once the library was hidden.

This reads the imports straight from the source and fails, offline, on the next one. It sees
`import x` statements only; packages that Django loads from dotted strings in settings
(whitenoise, psycopg) are outside its reach.
"""
from __future__ import annotations

import ast
import re
import sys
from importlib.metadata import packages_distributions
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RUNTIME_PACKAGES = ("scheduler", "ai", "solver", "export", "config")
# Optional alternative AEAD backend, deliberately not declared (see scheduler/crypto.py).
OPTIONAL = {"nacl"}


def _normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _declared(filename: str) -> set[str]:
    names = set()
    for line in (ROOT / filename).read_text().splitlines():
        match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", line.strip())
        if match:  # a comment line starts with "#", which the pattern rejects
            names.add(_normalise(match.group()))
    return names


def _imported_third_party() -> dict[str, str]:
    """{top-level module: first runtime file importing it}, minus stdlib and first-party."""
    found: dict[str, str] = {}
    for package in RUNTIME_PACKAGES:
        for path in sorted((ROOT / package).rglob("*.py")):
            if path.name.startswith("test_"):
                continue
            for node in ast.walk(ast.parse(path.read_text(), str(path))):
                if isinstance(node, ast.Import):
                    modules = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    modules = [node.module]
                else:
                    continue
                for module in modules:
                    top = module.split(".")[0]
                    if top not in sys.stdlib_module_names and top not in RUNTIME_PACKAGES:
                        found.setdefault(top, str(path.relative_to(ROOT)))
    return found


@pytest.mark.parametrize("requirements", ["requirements.txt", "requirements-lock.txt"])
def test_runtime_imports_are_declared(requirements):
    declared = _declared(requirements)
    distributions = packages_distributions()
    undeclared = {}
    for module, where in _imported_third_party().items():
        if module in OPTIONAL:
            continue
        owners = {_normalise(name) for name in distributions.get(module, [])}
        if not owners & declared:
            undeclared[module] = where
    assert not undeclared, (
        f"imported by the runtime but not declared in {requirements}: {undeclared}"
    )
