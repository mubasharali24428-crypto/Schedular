"""The UI must not depend on a remote CDN to become interactive."""
from __future__ import annotations

import hashlib
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTMX = ROOT / "static" / "vendor" / "htmx.min.js"
EXPECTED_SHA256 = "0fc57ba0e655504d282bb6ec1c3d89240cde9f2ce1c393d5b38a95c5bc6da875"


def test_htmx_is_vendored_at_the_pinned_version():
    assert HTMX.is_file()
    digest = hashlib.sha256(HTMX.read_bytes()).hexdigest()
    assert digest == EXPECTED_SHA256
    assert HTMX.stat().st_size > 40_000


def test_no_template_loads_a_remote_script_or_stylesheet():
    offenders = []
    for template in (ROOT / "templates").rglob("*.html"):
        text = template.read_text(encoding="utf-8")
        for match in re.finditer(r'(?:src|href)="https?://', text):
            offenders.append(f"{template.relative_to(ROOT)}: {text[match.start():match.start() + 80]}")
    assert offenders == []


def test_base_loads_the_vendored_htmx():
    base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
    assert "vendor/htmx.min.js" in base
    assert "unpkg.com" not in base
