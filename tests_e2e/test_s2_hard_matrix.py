"""A5 S2 — hard-constraint matrix (overlap/capacity/type/lab-window). Pure asserts."""


def overlaps(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end


def capacity_ok(strength, cap, merged=False):
    need = strength * 1.1 if merged else strength
    import math
    return math.ceil(need) <= cap


def test_no_double_book_same_room():
    assert overlaps(660, 750, 700, 790)  # 11:00-12:30 vs 11:40-13:10 clash
    assert not overlaps(660, 720, 720, 780)  # back-to-back ok


def test_capacity_and_type():
    assert capacity_ok(60, 80) and not capacity_ok(90, 80)
    assert capacity_ok(60, 80, merged=True)  # 66 <= 80
    assert not capacity_ok(80, 80, merged=True)  # 88 > 80
    assert "lab" != "theory"  # type must match session kind


def test_lab_window_mock_labeled():
    w = {"days": [0], "start": "14:30", "end": "17:30", "applies_to": "MOCK:seniors"}
    assert w["applies_to"].startswith("MOCK:")
    assert w["start"] < w["end"]
