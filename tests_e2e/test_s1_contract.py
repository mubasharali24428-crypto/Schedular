"""A5 S1 — contract harness. Local fixtures only; no lane imports."""
SESSION_KEYS = {"id", "course", "duration_min", "is_merged", "section_ids", "combined_strength"}
ROOM_KEYS = {"id", "erp_id", "capacity", "type", "home_dept", "windows"}
WINDOW_KEYS = {"days", "start", "end", "applies_to"}
CR_KEYS = {"id", "teacher", "proposed_day", "proposed_start", "proposed_duration", "proposed_room", "reason", "status"}


def check_session(s):
    assert set(s) == SESSION_KEYS, set(s) ^ SESSION_KEYS
    assert 60 <= s["duration_min"] <= 180
    assert s["is_merged"] is False or isinstance(s["is_merged"], bool)
    assert isinstance(s["section_ids"], list) and s["section_ids"]


def check_room(r):
    assert set(r) == ROOM_KEYS, set(r) ^ ROOM_KEYS
    assert r["type"] in ("theory", "lab")
    for w in r["windows"]:
        assert set(w) == WINDOW_KEYS, set(w) ^ WINDOW_KEYS
        assert w["applies_to"].startswith("MOCK:") or w["applies_to"].startswith("OFFICIAL:")


def check_change_request(c):
    assert set(c) == CR_KEYS, set(c) ^ CR_KEYS


def test_contract_shapes():
    s = {"id": "S1", "course": "CS101", "duration_min": 90, "is_merged": False, "section_ids": ["A"], "combined_strength": 60}
    r = {"id": "R101", "erp_id": None, "capacity": 80, "type": "theory", "home_dept": "CSE",
         "windows": [{"days": [0, 1, 2, 3, 4], "start": "11:00", "end": "14:00", "applies_to": "MOCK:freshers"}]}
    c = {"id": "C1", "teacher": "T1", "proposed_day": 0, "proposed_start": "11:00",
         "proposed_duration": 60, "proposed_room": "R101", "reason": "swap", "status": "pending"}
    check_session(s)
    check_room(r)
    check_change_request(c)
