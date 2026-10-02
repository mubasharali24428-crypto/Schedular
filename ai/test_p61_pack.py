"""A4 P61 verify — prompt versioning + cap-boundary enforcement on the demo path."""

from __future__ import annotations

import re

from ai import demo, limits, prompts, tools

CLOCK_RE = re.compile(r"\d{1,2}:\d{2}")


def test_pack_defaults_to_the_stamped_version():
    pack = prompts.prompt_pack()
    assert pack["version"] == prompts.PROMPT_VERSION == "v3"
    assert set(pack) == {"version", "prompts"}
    assert prompts.prompt_pack(version=prompts.PROMPT_VERSION) == pack


def test_pack_rejects_unknown_versions():
    for bad in ("v1", "v2", "v999", "", "latest"):
        try:
            prompts.prompt_pack(version=bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"version {bad!r} must raise ValueError")


def test_every_pack_prompt_carries_the_mock_truth():
    for name, text in prompts.prompt_pack()["prompts"].items():
        assert "MOCK" in text, name


def test_pack_carries_no_clock_times_of_its_own():
    for name, text in prompts.prompt_pack()["prompts"].items():
        assert not CLOCK_RE.search(text), name


def test_cap_lives_at_the_boundary_not_inside_the_helper():
    """P60 carried constraint: find_free_slot stays uncapped; the demo/assistant
    path must route through cap_free_slots. A wide query proves both halves."""
    raw = tools.find_free_slot([], demo.ROOMS, 60)
    assert len(raw) > limits.MAX_FREE_SLOTS == 50, "wide query must exceed the cap raw"
    capped = limits.cap_free_slots(raw)
    assert capped == raw[:50] and len(raw) > 50, "pure slice, input untouched"


def test_wide_row_query_is_capped_for_model_input():
    rows = [{"session_id": f"s{i}", "teacher": "t", "day": 0, "start": "08:00", "end": "09:00", "room_id": "r1"}
            for i in range(250)]
    assert len(tools.query_timetable(rows)) == 250, "raw helper stays uncapped"
    assert limits.cap_rows(tools.query_timetable(rows)) == rows[:100]


def test_golden_demo_runs_green_under_the_versioned_pack():
    """Prompt text unchanged, so goldens stay byte-identical; the pack's
    disclaimer is the text the frozen answers carry."""
    assert demo.drift() == {}
    pack_text = prompts.prompt_pack()["prompts"]["mock_disclaimer"]
    for name in demo.SAMPLES:
        assert pack_text in demo.load(name)["answer"], name
