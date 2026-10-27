"""Conversation -> Markdown transcript. Pure and testable.

Tool messages (engine payloads behind an attached chart) are skipped so the
transcript reads as the human/assistant dialogue, not raw JSON.
"""
from __future__ import annotations

_LABELS = {"user": "You", "assistant": "Scheduler assistant",
           "system": "Context", "tool": "Tool"}


def to_markdown(title: str, messages) -> str:
    """messages: iterable of (role, content). Returns a Markdown document."""
    out = [f"# {title or 'Conversation'}", ""]
    for role, content in messages:
        if role == "tool":
            continue
        out.append(f"**{_LABELS.get(role, str(role).title())}:**")
        out.append("")
        out.append((content or "").strip())
        out.append("")
    return "\n".join(out).rstrip() + "\n"
