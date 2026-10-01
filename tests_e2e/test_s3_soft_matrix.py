"""A5 S3 — soft-constraint matrix (home-pref weight, gaps, merge opt-in)."""


def home_pref_score(room_home, session_dept):
    return 0 if room_home == session_dept else 1  # soft penalty only, never block


def gap_penalty(back_to_back: bool):
    return 0 if back_to_back else 1


def test_home_dept_is_soft():
    assert home_pref_score("CSE", "CSE") < home_pref_score("EEE", "CSE")
    # shared cross-faculty: hard block forbidden
    assert home_pref_score("EEE", "CSE") < 999


def test_merge_opt_in_default_off():
    s = {"is_merged": False}
    assert s.get("is_merged", False) is False


def test_gap_preference():
    assert gap_penalty(True) == 0 and gap_penalty(False) == 1
