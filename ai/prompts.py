"""A4 S8 — prompts and MOCK disclaimers.

Two things here are structural rather than stylistic:

* the prefilled fresher/senior lab windows in this system are MOCK data, so the
  wording never states a clock time of its own — times live in the room window
  table, and the prompt only ever *points at* them. A prompt that hardcodes a
  window is the failure AGENTS.md calls out.
* the assistant proposes and the solver decides: the prompt says tools-only, and
  the S5 registry enforces it, so the rule does not depend on the model's mood.
"""

from __future__ import annotations

from ai import tools

MOCK_DISCLAIMER = (
    "Lab window timings in this system are MOCK placeholder data, not official timings. "
    "Confirm them with the department before relying on them."
)

UNSTAMPED_NOTE = (
    "This answer uses field(s) {fields} that are not part of the frozen contract yet; treat them as provisional."
)

_CORE = """You are the timetable assistant for a faculty scheduler.
- You never write, publish or apply a timetable. You call tools; the solver decides.
- Never invent a course, teacher, room or time that is not in the data you were given.
- Flagged import rows need a human decision: never auto-accept one, never hide a flag.
- Propose a same-day room swap first; a day move only when the teacher explicitly asked for one.
- When something is blocked, name what is blocked and who has to decide.
- Carry the MOCK disclaimer whenever lab windows or room timings are involved.
- If a result does not validate, say you cannot read it instead of describing it.
"""


def system_prompt(extra: str = "") -> str:
    """Core rules + the live tool list, so the prompt cannot drift from the registry."""
    lines = [_CORE.strip(), "Available tools:"]
    lines.extend(f"- {line}" for line in tools.describe())
    if extra.strip():
        lines.append(extra.strip())
    return "\n".join(lines)


def annotate(text: str, mock_used: bool = False, unstamped=()) -> str:
    """Append the disclosures this text needs; idempotent, so calling twice is safe."""
    out = text.strip()
    if mock_used and MOCK_DISCLAIMER not in out:
        out = f"{out}\n\n{MOCK_DISCLAIMER}" if out else MOCK_DISCLAIMER
    if unstamped:
        note = UNSTAMPED_NOTE.format(fields=", ".join(sorted(unstamped)))
        if note not in out:
            out = f"{out}\n\n{note}" if out else note
    return out


def preview_disclaimer() -> str:
    """Shown above an import preview; the MOCK warning always rides along."""
    return f"Nothing is imported until you accept or reject every flagged row. {MOCK_DISCLAIMER}"


# P61: prompt texts are versioned so the golden demo can pin what it ran under.
# Text unchanged since S8 — this stamps the baseline, it does not rewrite wording.
PROMPT_VERSION = "v3"


def prompt_pack(version: str = PROMPT_VERSION) -> dict:
    """Versioned prompt bundle: {version, prompts}. Unknown version -> ValueError.

    Every entry carries the MOCK disclaimer (directly or via the core rules), so
    a pack can never silently drop the MOCK truth the lane depends on.
    """
    if version != PROMPT_VERSION:
        raise ValueError(f"unknown prompt version {version!r}; available: {PROMPT_VERSION}")
    return {
        "version": PROMPT_VERSION,
        "prompts": {
            "system": system_prompt(),
            "mock_disclaimer": MOCK_DISCLAIMER,
            "preview": preview_disclaimer(),
        },
    }
