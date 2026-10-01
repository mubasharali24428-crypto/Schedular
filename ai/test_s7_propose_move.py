"""A4 S7 verify — same-day first, day moves only on an explicit ask, never an edit.

A4 may not call the other lane's solver (no cross-lane imports before S10), so the
request/result pair here is hand-built and internally consistent — which is also
what makes the test readable.
"""

from __future__ import annotations

from copy import deepcopy

from ai.proposals import CHANGE_REQUEST_KEYS, propose_move


def session(session_id, teacher_id, sections=("CSE-A",), duration=90):
    return {
        "id": session_id,
        "course": session_id.upper(),
        "duration_min": duration,
        "section_ids": list(sections),
        "combined_strength": 60,
        "teacher_id": teacher_id,
    }


def request(sessions) -> dict:
    return {"sessions": sessions, "rooms": [{"id": "r1"}, {"id": "r2"}], "change_requests": []}


def result(assignments) -> dict:
    return {"assignments": assignments, "conflicts": [], "score": 0}


SIMPLE_REQUEST = request([session("s1", "t-rao"), session("s2", "t-iyer", sections=("CSE-B",))])
SIMPLE_RESULT = result(
    [
        {"session_id": "s1", "day": 3, "start": "08:00", "end": "09:30", "room_id": "r1"},
        {"session_id": "s2", "day": 0, "start": "08:00", "end": "09:30", "room_id": "r2"},
    ]
)


def busy_day_request():
    """Day 3 is impossible to swap into: the section fills r1 and another section
    fills r2 for the whole day, so not even the class's own time slot can move rooms.

    A first attempt at this fixture only filled r1 and the engine correctly found the
    class's own slot in r2 — the fixture was wrong, not the engine.
    """
    sessions = [session("s1", "t-rao", duration=120)]
    assignments = [{"session_id": "s1", "day": 3, "start": "08:00", "end": "10:00", "room_id": "r1"}]
    starts = ("08:00", "10:00", "12:00", "14:00", "16:00")
    for index, start in enumerate(starts):
        end = f"{int(start[:2]) + 2:02d}:00"
        filler = session(f"same-{index}", f"t-a{index}", duration=120)
        sessions.append(filler)
        assignments.append({"session_id": filler["id"], "day": 3, "start": start, "end": end, "room_id": "r1"})
        rival = session(f"rival-{index}", f"t-z{index}", sections=("CSE-Z",), duration=120)
        sessions.append(rival)
        assignments.append({"session_id": rival["id"], "day": 3, "start": start, "end": end, "room_id": "r2"})
    return request(sessions), result(assignments)


def test_a_same_day_room_swap_is_preferred_and_needs_no_approval():
    proposal = propose_move(SIMPLE_REQUEST, SIMPLE_RESULT, "t-rao")
    assert proposal["ok"] and proposal["same_day"] is True
    assert proposal["requires_explicit_approval"] is False
    change = proposal["change_request"]
    assert change["proposed_day"] == 3 and change["proposed_room"] == "r2" and change["status"] == "pending"


def test_the_request_is_the_frozen_shape_and_carries_no_unstamped_flag():
    change = propose_move(SIMPLE_REQUEST, SIMPLE_RESULT, "t-rao")["change_request"]
    assert tuple(change) == CHANGE_REQUEST_KEYS
    assert "allow_day_move" not in change, "A2's unstamped flag must stay out of the contract shape"


def test_no_same_day_slot_means_no_proposal_until_the_day_move_is_wanted():
    request_payload, result_payload = busy_day_request()
    proposal = propose_move(request_payload, result_payload, "t-rao")
    assert proposal["ok"] is False and proposal["change_request"] is None
    assert "ask the teacher before moving the day" in proposal["notes"][0]


def test_an_explicit_ask_produces_a_day_move_that_still_needs_approval():
    request_payload, result_payload = busy_day_request()
    proposal = propose_move(request_payload, result_payload, "t-rao", allow_day_move=True)
    assert proposal["ok"] and proposal["same_day"] is False
    assert proposal["requires_explicit_approval"] is True
    assert proposal["change_request"]["proposed_day"] != 3
    assert "MOVES the class to another day" in proposal["notes"][0]


def test_a_missing_teacher_id_is_admitted_rather_than_guessed():
    payload = {"sessions": [{"id": "s1", "course": "CS101", "duration_min": 90, "section_ids": ["CSE-A"], "combined_strength": 60}],
               "rooms": [{"id": "r1"}]}
    proposal = propose_move(payload, SIMPLE_RESULT, "t-rao")
    assert proposal["ok"] is False and "no teacher_id" in proposal["notes"][0]


def test_an_unknown_teacher_is_reported_plainly():
    proposal = propose_move(SIMPLE_REQUEST, SIMPLE_RESULT, "t-nobody")
    assert proposal["ok"] is False and "no placed class" in proposal["notes"][0]


def test_the_assistant_never_edits_the_result_it_reads():
    for allow in (False, True):
        result_snapshot = deepcopy(SIMPLE_RESULT)
        request_snapshot = deepcopy(SIMPLE_REQUEST)
        propose_move(SIMPLE_REQUEST, SIMPLE_RESULT, "t-rao", allow_day_move=allow)
        assert SIMPLE_RESULT == result_snapshot and SIMPLE_REQUEST == request_snapshot
