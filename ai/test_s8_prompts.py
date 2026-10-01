"""A4 S8 verify — prompts carry the MOCK truth and no clock times of their own."""

from __future__ import annotations

import re

from ai import fixtures, prompts, tools
from ai.confirm import build_preview, confirm
from ai.ingest import extract_csv

CLOCK_RE = re.compile(r"\d{1,2}:\d{2}")


def test_the_prompt_never_hardcodes_a_window_time():
    """MOCK timings live in the room window table, never in prompt text."""
    for text in (prompts.MOCK_DISCLAIMER, prompts.UNSTAMPED_NOTE, prompts.system_prompt(), prompts.preview_disclaimer()):
        assert not CLOCK_RE.search(text), text


def test_the_disclaimer_admits_mock_data_is_not_official():
    assert "MOCK" in prompts.MOCK_DISCLAIMER
    assert "not official" in prompts.MOCK_DISCLAIMER
    assert "MOCK" in prompts.system_prompt()


def test_the_system_prompt_lists_the_live_tool_registry():
    prompt = prompts.system_prompt()
    for line in tools.describe():
        assert line in prompt, line
    assert "never write, publish or apply" in prompt
    assert "solver decides" in prompt


def test_the_prompt_forbids_the_failure_modes_this_lane_is_scared_of():
    prompt = prompts.system_prompt()
    for rule in ("Never invent", "never auto-accept", "same-day room swap first", "cannot read it"):
        assert rule in prompt, rule


def test_annotate_adds_only_what_is_owed_and_is_idempotent():
    plain = prompts.annotate("CS101 moved to Tuesday.")
    assert plain == "CS101 moved to Tuesday."
    once = prompts.annotate("Lab block placed.", mock_used=True)
    assert once.count(prompts.MOCK_DISCLAIMER) == 1
    assert prompts.annotate(once, mock_used=True) == once, "annotating twice must not double the disclaimer"
    stamped = prompts.annotate("Moved.", unstamped=["teacher_id", "dept"])
    assert "dept, teacher_id" in stamped and "provisional" in stamped


def test_previews_are_born_with_the_disclaimer_and_confirm_notices_a_missing_one():
    preview = build_preview(extract_csv(fixtures.text_of("csv-basic")))
    assert preview["disclaimer"] == prompts.preview_disclaimer()
    assert not any("MOCK disclaimer" in note for note in confirm(preview)["notes"])

    stripped = dict(preview, disclaimer=None)
    assert any("MOCK disclaimer" in note for note in confirm(stripped)["notes"])
