"""A6 — exam-week placement engine (pure dicts, no Django).

A second product from the built grid: ExamSitting rows are VALIDATED today
(clashes refused at creation), but nothing PLACES exams. This module plans a
week of exam sittings from exam requests + rooms:

  hard: capacity, room type, room windows (solver.windows), room overlap,
        section no-overlap (a student cannot sit two exams at once — exams
        sharing a section never overlap), invigilator no-overlap
  soft: a section sitting two exams on one day costs EXAM_SAME_DAY (5) per
        extra sitting — spreading a cohort's exams across the week is what a
        registrar does by hand

Greedy hardest-first (students desc, section count desc, id) with
deterministic candidate ranking (same-day repeat cost, then earlier day,
earlier start, room order). Unplaceable exams come back in `conflicts` with
the frozen timetable contract's conflict shape — not a new one.

Additive-experimental per the W31 precedent: its own request/result shapes,
nothing in the frozen timetable contract touches it. The shape awaits an A0
freeze before any surface depends on it.
"""
from __future__ import annotations

from solver.grid import _schedulable_days, overlaps, start_times, to_hhmm
from solver.windows import allows as windows_allow

EXAM_SAME_DAY = 5

CONFLICT_CODES = ("unplaced_exam", "no_free_invigilator")


def _sections(exam: dict) -> set:
    return set(exam.get("section_ids") or [])


def plan_exams(request: dict) -> dict:
    """Place every exam for the week. Raises ContractError on payload drift
    (the timetable payload validator still gates the shared shapes)."""
    from solver.types import ContractError, normalize_room  # rooms reuse the frozen shape

    exams = request.get("exams")
    if not isinstance(exams, list):
        raise ContractError("ExamRequest", ["exams must be a list"])
    for exam in exams:
        if not isinstance(exam, dict) or not exam.get("id"):
            raise ContractError("ExamRequest", ["each exam needs an id"])
        if not isinstance(exam.get("students"), int) or exam["students"] < 0:
            raise ContractError("ExamRequest", [f"exam {exam.get('id')!r} needs integer students"])
        duration = exam.get("duration_min")
        if not isinstance(duration, int) or not 30 <= duration <= 240:
            raise ContractError("ExamRequest", [f"exam {exam.get('id')!r} duration_min must be 30-240"])

    rooms_map = {}
    for raw in request.get("rooms", []):
        room = normalize_room(raw)  # reuses the frozen Room validator
        rooms_map[room["id"]] = room
    room_order = [room["id"] for room in request.get("rooms", [])]
    days = _schedulable_days(rooms_map)

    busy = {"room": {}, "invigilator": {}, "section": {}}
    section_days: dict = {}
    # Existing sittings occupy their slots before planning starts, so a plan
    # never collides with what the department already reserved by hand.
    for row in request.get("existing_sittings", []):
        day, start, end = row["day"], row["start"], row["end"]
        busy["room"].setdefault((row["room_id"], day), []).append((start, end))
        if row.get("invigilator"):
            busy["invigilator"].setdefault((row["invigilator"], day), []).append((start, end))
        for section in row.get("section_ids") or []:
            busy["section"].setdefault((section, day), []).append((start, end))
            section_days[(section, day)] = section_days.get((section, day), 0) + 1

    placements, conflicts = [], []
    ordered = sorted(exams, key=lambda e: (-e["students"], -len(_sections(e)), e["id"]))
    for exam in ordered:
        duration = exam["duration_min"]
        required = exam.get("required_room_type")
        invigilators = list(exam.get("invigilators") or [])
        best = None
        for day in days:
            for start in start_times(duration):
                end = start + duration
                for room_id in room_order:
                    room = rooms_map[room_id]
                    if room["capacity"] < exam["students"]:
                        continue
                    if required and room["type"] != required:
                        continue
                    if not windows_allow(room["windows"], day, start, end, exam.get("windows_group")):
                        continue
                    if any(overlaps(start, end, s, e) for s, e in busy["room"].get((room_id, day), ())):
                        continue
                    if any(overlaps(start, end, s, e)
                           for sec in _sections(exam) for s, e in busy["section"].get((sec, day), ())):
                        continue
                    # Invigilation is satisfiable when ANY listed invigilator is
                    # free — the free ones take the sitting.
                    if invigilators and not any(
                            not overlaps(start, end, s, e)
                            for inv in invigilators
                            for s, e in busy["invigilator"].get((inv, day), ()) or [(0, 0)]):
                        continue
                    repeat = sum(section_days.get((sec, day), 0) for sec in _sections(exam))
                    rank = (repeat, day, start, room_order.index(room_id))
                    if best is None or rank < best[0]:
                        best = (rank, day, start, end, room_id)
        if best is None:
            conflicts.append({"code": "unplaced_exam", "exam_id": exam["id"],
                              "detail": "no feasible slot under capacity/type/windows/overlap"})
            continue
        _rank, day, start, end, room_id = best
        chosen = [inv for inv in invigilators
                  if not any(overlaps(start, end, s, e)
                             for s, e in busy["invigilator"].get((inv, day), ()))]
        if invigilators and not chosen:
            conflicts.append({"code": "no_free_invigilator", "exam_id": exam["id"],
                              "detail": "listed invigilators are all busy at the chosen slot"})
        for sec in _sections(exam):
            section_days[(sec, day)] = section_days.get((sec, day), 0) + 1
            busy["section"].setdefault((sec, day), []).append((start, end))
        busy["room"].setdefault((room_id, day), []).append((start, end))
        for inv in chosen:
            busy["invigilator"].setdefault((inv, day), []).append((start, end))
        placements.append({"exam_id": exam["id"], "day": day, "start": to_hhmm(start),
                           "end": to_hhmm(end), "room_id": room_id, "invigilators": chosen})

    score = sum(EXAM_SAME_DAY * (count - 1) for count in section_days.values() if count > 1)
    return {"placements": placements, "conflicts": conflicts, "score": score}
