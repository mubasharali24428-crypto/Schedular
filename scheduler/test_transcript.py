"""scheduler.transcript: conversation -> Markdown."""
from __future__ import annotations

from scheduler import transcript


def test_markdown_has_roles_and_skips_tool_payloads():
    md = transcript.to_markdown(
        "Clash plan",
        [("user", "Hi"), ("assistant", "Hello"), ("tool", '{"spec": 1}')])
    assert md.startswith("# Clash plan")
    assert "**You:**" in md and "Hi" in md
    assert "**Scheduler assistant:**" in md and "Hello" in md
    assert '{"spec": 1}' not in md          # engine payload stays out of the transcript


def test_blank_title_falls_back():
    assert transcript.to_markdown("", []).startswith("# Conversation")
