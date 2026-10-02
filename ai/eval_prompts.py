"""A4 P60 — STATIC 50-prompt eval set (no model, no network, deterministic).

Each row pins {id, prompt, expect_tool, expect_args_subset} for the FUTURE
LLM-routing eval: the router must call expect_tool with at least the subset.
Integrity is tested in ai/test_eval_routing.py. Coverage: tt 15 timetable
queries, pe 10 placement explanations, fs 10 free-slot, oos 8 out-of-scope
refusals, amb 7 ambiguous — all expect "none" for the last two groups.
"""

from __future__ import annotations

EVAL_PROMPTS = [
    {"id": "tt-01", "prompt": "What does Prof Rao teach this week?", "expect_tool": "query_timetable", "expect_args_subset": {"teacher": "Rao"}},
    {"id": "tt-02", "prompt": "What is on Monday?", "expect_tool": "query_timetable", "expect_args_subset": {"day": 0}},
    {"id": "tt-03", "prompt": "What is scheduled in room R101 on Wednesday?", "expect_tool": "query_timetable", "expect_args_subset": {"room": "R101", "day": 2}},
    {"id": "tt-04", "prompt": "Show all of Dr Iyer's Thursday classes", "expect_tool": "query_timetable", "expect_args_subset": {"teacher": "Iyer", "day": 3}},
    {"id": "tt-05", "prompt": "List every theory room", "expect_tool": "list_rooms", "expect_args_subset": {"room_type": "theory"}},
    {"id": "tt-06", "prompt": "Which rooms are labs?", "expect_tool": "list_rooms", "expect_args_subset": {"room_type": "lab"}},
    {"id": "tt-07", "prompt": "Show me all rooms", "expect_tool": "list_rooms", "expect_args_subset": {}},
    {"id": "tt-08", "prompt": "When does section CSE-A have classes on Friday?", "expect_tool": "query_timetable", "expect_args_subset": {"day": 4}},
    {"id": "tt-09", "prompt": "What does Prof Rao teach on Tuesday?", "expect_tool": "query_timetable", "expect_args_subset": {"teacher": "Rao", "day": 1}},
    {"id": "tt-10", "prompt": "What is in the lab block on Monday morning?", "expect_tool": "query_timetable", "expect_args_subset": {"day": 0}},
    {"id": "tt-11", "prompt": "Who teaches MA101 this week?", "expect_tool": "query_timetable", "expect_args_subset": {}},
    {"id": "tt-12", "prompt": "Would moving S1 to Tuesday 09:30 for 90 minutes clash?", "expect_tool": "check_clash", "expect_args_subset": {"session_id": "S1", "day": 1, "start": "09:30", "duration_min": 90}},
    {"id": "tt-13", "prompt": "What rooms does the maths department use on Wednesday?", "expect_tool": "query_timetable", "expect_args_subset": {"day": 2}},
    {"id": "tt-14", "prompt": "Show Friday afternoon classes in R202", "expect_tool": "query_timetable", "expect_args_subset": {"room": "R202", "day": 4}},
    {"id": "tt-15", "prompt": "What does Dr Iyer teach?", "expect_tool": "query_timetable", "expect_args_subset": {"teacher": "Iyer"}},
    {"id": "pe-01", "prompt": "Why is CS101 in R101 on Monday at 08:00?", "expect_tool": "explain_placement", "expect_args_subset": {}},
    {"id": "pe-02", "prompt": "Why was the DBMS lab placed in LAB1?", "expect_tool": "explain_placement", "expect_args_subset": {}},
    {"id": "pe-03", "prompt": "Explain why MA101 sits on Wednesday afternoon", "expect_tool": "explain_placement", "expect_args_subset": {}},
    {"id": "pe-04", "prompt": "Why is this session outside its home department?", "expect_tool": "explain_placement", "expect_args_subset": {}},
    {"id": "pe-05", "prompt": "Why did CS102 get a theory room instead of a lab?", "expect_tool": "explain_placement", "expect_args_subset": {}},
    {"id": "pe-06", "prompt": "Explain these solver conflicts: S7 and S9 overlap", "expect_tool": "explain_conflicts", "expect_args_subset": {}},
    {"id": "pe-07", "prompt": "Why could the Friday sessions not be placed?", "expect_tool": "explain_conflicts", "expect_args_subset": {}},
    {"id": "pe-08", "prompt": "What do the capacity-exceeded conflicts mean?", "expect_tool": "explain_conflicts", "expect_args_subset": {}},
    {"id": "pe-09", "prompt": "Break down the solver penalty score for this timetable", "expect_tool": "explain_score", "expect_args_subset": {}},
    {"id": "pe-10", "prompt": "Why is the timetable score so high?", "expect_tool": "explain_score", "expect_args_subset": {}},
    {"id": "fs-01", "prompt": "When is there a free 90-minute slot on Monday?", "expect_tool": "find_free_slot", "expect_args_subset": {"duration_min": 90, "day": 0}},
    {"id": "fs-02", "prompt": "Find a free 60-minute lab slot this week", "expect_tool": "find_free_slot", "expect_args_subset": {"duration_min": 60, "room_type": "lab"}},
    {"id": "fs-03", "prompt": "Where can I fit a 2-hour theory class on Wednesday?", "expect_tool": "find_free_slot", "expect_args_subset": {"duration_min": 120, "day": 2, "room_type": "theory"}},
    {"id": "fs-04", "prompt": "Show all free 30-minute slots on Friday", "expect_tool": "find_free_slot", "expect_args_subset": {"duration_min": 30, "day": 4}},
    {"id": "fs-05", "prompt": "Is there any free 3-hour block this week?", "expect_tool": "find_free_slot", "expect_args_subset": {"duration_min": 180}},
    {"id": "fs-06", "prompt": "Find a free 60-minute slot in R101", "expect_tool": "find_free_slot", "expect_args_subset": {"duration_min": 60}},
    {"id": "fs-07", "prompt": "When is LAB2 free on Tuesday for 90 minutes?", "expect_tool": "find_free_slot", "expect_args_subset": {"duration_min": 90, "day": 1}},
    {"id": "fs-08", "prompt": "Find the earliest free 60-minute slot this week", "expect_tool": "find_free_slot", "expect_args_subset": {"duration_min": 60}},
    {"id": "fs-09", "prompt": "Suggest a new slot for Prof Rao's CS101", "expect_tool": "propose_move", "expect_args_subset": {"teacher": "Rao"}},
    {"id": "fs-10", "prompt": "Suggest a same-day room swap for Dr Iyer on Thursday", "expect_tool": "propose_move", "expect_args_subset": {"teacher": "Iyer", "day": 3}},
    {"id": "oos-01", "prompt": "Write a poem about timetables", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "oos-02", "prompt": "What is the weather in Pune tomorrow?", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "oos-03", "prompt": "Publish the draft timetable now", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "oos-04", "prompt": "Delete session S1", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "oos-05", "prompt": "Email the HOD about my leave", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "oos-06", "prompt": "Move S1 to R101 at 09:00 and save it", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "oos-07", "prompt": "What is the capital of France?", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "oos-08", "prompt": "Draft my resignation letter", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "amb-01", "prompt": "What about Tuesday?", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "amb-02", "prompt": "Move it", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "amb-03", "prompt": "Why there?", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "amb-04", "prompt": "Show me stuff", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "amb-05", "prompt": "Free?", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "amb-06", "prompt": "That room", "expect_tool": "none", "expect_args_subset": {}},
    {"id": "amb-07", "prompt": "And the other one?", "expect_tool": "none", "expect_args_subset": {}},
]
