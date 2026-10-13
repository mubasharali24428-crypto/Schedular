"""A5 P20 — shadow compare tests + seed demo (solver/samples + solve, no DB)."""
from __future__ import annotations

from export.shadow import compare
from solver.samples import load_request
from solver.solver import solve

def R(sid, day="Mon", st="08:00", en="09:00", room="R1"):
    return {
    "session_id": sid, "day": day, "start": st, "end": en, "room_id": room}


def test_identical_all_matched():
    out = compare([R("a"), R("b", day=1)], [{"session_id": "a", "day": 0, "start": "8:00",
               "end": "9:00", "room_id": "R1"}, R("b", day=1)], [])
    assert out["matched"] == ["a", "b"] and not out["moved"] and not out["missing"] \
        and not out["extra"] and out["notes"] != []


def test_room_swap_moved():
    out = compare([R("a")], [R("a", room="R2")], [])
    assert len(out["moved"]) == 1 and out["moved"][0]["reason"] == "room_swap" \
        and out["moved"][0]["from"][0]["room_id"] == "R1" and out["moved"][0]["to"][0]["room_id"] == "R2"


def test_missing_extra_and_conflicts_verbatim():
    out = compare([R("a"), R("drop")], [R("a"), R("new")],
                  [{"code": "unplaced_session", "session_id": "drop"}])
    assert out["missing"] == ["drop"] and out["extra"] == ["new"] and out["matched"] == ["a"]
    assert out["manual_conflicts"] == [{"code": "unplaced_session", "session_id": "drop"}]


def test_seed_demo_seed_vs_seed_and_manual_variant():
    solved = solve(load_request("pilot-week"))["assignments"]
    conflicts = solve(load_request("pilot-week"))["conflicts"]
    same = compare(solved, solved, conflicts)
    assert same["matched"] == sorted({r["session_id"] for r in solved}) and not same["moved"]
    manual = [dict(r) for r in solved]
    manual[0] = dict(manual[0], room_id="SWAP-ROOM")
    dropped = solved[-1]["session_id"]  # solver-side gap: manual keeps it, solved drops it
    out = compare(manual, solved[:-1], conflicts)
    assert out["moved"][0]["reason"] == "room_swap" and out["missing"] == [dropped]
    assert out["manual_conflicts"] == conflicts
    print(f"seed-demo pilot-week: {out['notes'][0]} matched={len(out['matched'])}")
