"""A4 P60 verify — the eval SET's integrity, NOT live routing.

FAIL-LOUD: no model key exists in this repo, so there is deliberately NO LLM
router here and no rule-based stub pretending to be one. The live
LLM-routing eval (prompt -> model -> tool call -> expect_tool/args match)
runs only when a model key exists; until then these tests pin the set so the
future eval measures the model, not a drifting fixture.
"""

from __future__ import annotations

import json

from ai import eval_prompts, tools

ALLOWED = set(tools.names()) | {"query_timetable", "explain_placement", "find_free_slot", "none"}


def test_set_has_50_rows_with_unique_ids():
    ids = [row["id"] for row in eval_prompts.EVAL_PROMPTS]
    assert len(ids) == 50 and len(set(ids)) == 50


def test_every_row_has_the_contract_shape():
    for row in eval_prompts.EVAL_PROMPTS:
        assert set(row) == {"id", "prompt", "expect_tool", "expect_args_subset"}, row["id"]
        assert isinstance(row["prompt"], str) and row["prompt"].strip(), row["id"]
        assert isinstance(row["expect_args_subset"], dict), row["id"]


def test_expect_tool_is_one_of_the_8_tools_or_none():
    assert len(ALLOWED - {"none"}) == 8, "5 registry tools + 3 P59 helpers"
    for row in eval_prompts.EVAL_PROMPTS:
        assert row["expect_tool"] in ALLOWED, row["id"]


def test_args_subsets_are_json_serializable():
    for row in eval_prompts.EVAL_PROMPTS:
        json.dumps(row["expect_args_subset"])


def test_category_coverage_matches_the_spec():
    prefixes = [row["id"].split("-")[0] for row in eval_prompts.EVAL_PROMPTS]
    assert {p: prefixes.count(p) for p in set(prefixes)} == {"tt": 15, "pe": 10, "fs": 10, "oos": 8, "amb": 7}
    refusals = [row for row in eval_prompts.EVAL_PROMPTS if row["id"][:3] in ("oos", "amb")]
    assert refusals and all(row["expect_tool"] == "none" for row in refusals)
