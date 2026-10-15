"""CSE Department — realistic weekly timetable dataset (3 semesters, 2026-ODD).

This is a data module only; import it in a management command to write rows.
All times are MOCK until official timings replace them.

It is also the authoritative teacher->department map for the whole project
(`teacher_department_map` below): COURSES + SECTIONS are the only fixture data
that places a teacher name in a department, so seed_mock derives its four names
from here rather than repeating a second, hand-maintained copy.
"""
from __future__ import annotations

SEMESTER = "2026-ODD"
DEPARTMENT = "CSE"

# --- Rooms ---
ROOMS = [
    {"id": "R101", "capacity": 100, "type": "theory", "home_dept": "CSE",
     "windows": [{"days": [0, 1, 2, 3, 4], "start": "08:00", "end": "18:00", "applies_to": "MOCK:all"}]},
    {"id": "R102", "capacity": 80, "type": "theory", "home_dept": "CSE",
     "windows": [{"days": [0, 1, 2, 3, 4], "start": "08:00", "end": "18:00", "applies_to": "MOCK:all"}]},
    {"id": "R103", "capacity": 60, "type": "theory", "home_dept": "CSE",
     "windows": [{"days": [0, 1, 2, 3, 4], "start": "08:00", "end": "18:00", "applies_to": "MOCK:all"}]},
    {"id": "L201", "capacity": 80, "type": "lab", "home_dept": "CSE",
     "windows": [{"days": [0, 1, 2, 3, 4], "start": "11:00", "end": "17:00", "applies_to": "MOCK:freshers"},
                 {"days": [0, 1, 2, 3, 4], "start": "14:30", "end": "17:30", "applies_to": "MOCK:seniors"}]},
    {"id": "L202", "capacity": 80, "type": "lab", "home_dept": "CSE",
     "windows": [{"days": [0, 1, 2, 3, 4], "start": "11:00", "end": "17:00", "applies_to": "MOCK:freshers"},
                 {"days": [0, 1, 2, 3, 4], "start": "14:30", "end": "17:30", "applies_to": "MOCK:seniors"}]},
    {"id": "L203", "capacity": 60, "type": "lab", "home_dept": "CSE",
     "windows": [{"days": [0, 1, 2, 3, 4], "start": "11:00", "end": "17:00", "applies_to": "MOCK:freshers"},
                 {"days": [0, 1, 2, 3, 4], "start": "14:30", "end": "17:30", "applies_to": "MOCK:seniors"}]},
]

# --- Sections (3 semesters) ---
SECTIONS = [
    ("A1", "CSE"), ("A2", "CSE"),      # 1st semester
    ("B1", "CSE"), ("B2", "CSE"),      # 3rd semester
    ("C1", "CSE"), ("C2", "CSE"),      # 5th semester
]

# --- Teachers ---
TEACHERS = [
    "t-rao", "t-iyer", "t-menon", "t-shah", "t-gupta", "t-joshi",
    "t-nair", "t-patel", "t-kumar", "t-singh",
]

# --- Courses per semester ---
# Format: (course_code, course_name, duration_min, is_merged, sections_list, combined_strength, teacher, required_room_type, windows_group)
# duration: 60, 90, 120, 180
# merged: True means one teacher teaches multiple sections together in one room
# windows_group: "freshers" for 1st sem (11-17 lab), "seniors" for 3rd/5th (lab access 14-17)

COURSES = [
    # --- 1st Semester (freshers) ---
    # Theory
    ("CS101", "Programming Fundamentals", 90, False, ["A1", "A2"], 120, "t-rao", None, None),
    ("CS102", "Discrete Mathematics", 60, False, ["A1"], 60, "t-iyer", None, None),
    ("CS102", "Discrete Mathematics", 60, False, ["A2"], 60, "t-menon", None, None),
    ("HS101", "Communication Skills", 60, False, ["A1", "A2"], 120, "t-shah", None, None),
    ("MA101", "Calculus", 90, False, ["A1", "A2"], 120, "t-gupta", None, None),
    # Lab
    ("CS101-LAB", "Programming Lab", 120, False, ["A1"], 60, "t-nair", "lab", "freshers"),
    ("CS101-LAB", "Programming Lab", 120, False, ["A2"], 60, "t-patel", "lab", "freshers"),
    ("PH101-LAB", "Physics Lab", 120, False, ["A1"], 60, "t-kumar", "lab", "freshers"),
    ("PH101-LAB", "Physics Lab", 120, False, ["A2"], 60, "t-singh", "lab", "freshers"),

    # --- 3rd Semester ---
    # Theory
    ("CS201", "Data Structures", 90, False, ["B1", "B2"], 120, "t-rao", None, None),
    ("CS202", "Computer Organization", 90, False, ["B1"], 60, "t-iyer", None, None),
    ("CS202", "Computer Organization", 90, False, ["B2"], 60, "t-menon", None, None),
    ("CS203", "Operating Systems", 90, False, ["B1", "B2"], 120, "t-shah", None, None),
    ("MA201", "Probability & Statistics", 60, False, ["B1", "B2"], 120, "t-gupta", None, None),
    # Lab
    ("CS201-LAB", "Data Structures Lab", 120, False, ["B1"], 60, "t-nair", "lab", "seniors"),
    ("CS201-LAB", "Data Structures Lab", 120, False, ["B2"], 60, "t-patel", "lab", "seniors"),
    ("CS203-LAB", "OS Lab", 120, False, ["B1"], 60, "t-kumar", "lab", "seniors"),
    ("CS203-LAB", "OS Lab", 120, False, ["B2"], 60, "t-singh", "lab", "seniors"),

    # --- 5th Semester ---
    # Theory (some merged electives)
    ("CS301", "Database Systems", 90, False, ["C1"], 60, "t-rao", None, None),
    ("CS301", "Database Systems", 90, False, ["C2"], 60, "t-iyer", None, None),
    ("CS302", "Computer Networks", 90, False, ["C1", "C2"], 120, "t-menon", None, None),
    ("CS303", "Compiler Design", 90, False, ["C1"], 60, "t-shah", None, None),
    ("CS303", "Compiler Design", 90, False, ["C2"], 60, "t-gupta", None, None),
    ("CS304", "Machine Learning (Elective)", 90, True, ["C1", "C2"], 72, "t-nair", None, None),  # merged
    # Lab
    ("CS301-LAB", "Database Lab", 120, False, ["C1"], 60, "t-patel", "lab", "seniors"),
    ("CS301-LAB", "Database Lab", 120, False, ["C2"], 60, "t-kumar", "lab", "seniors"),
    ("CS304-LAB", "ML Lab (Elective)", 120, False, ["C1"], 40, "t-singh", "lab", "seniors"),
    ("CS304-LAB", "ML Lab (Elective)", 120, False, ["C2"], 40, "t-singh", "lab", "seniors"),
]


def teacher_department_map(names=None, courses=None, sections=None, teachers=None) -> dict:
    """teacher name -> department code, derived from THIS module's dataset.

    The chain is teacher -> COURSES -> section codes -> SECTIONS -> department,
    i.e. exactly the chain migration 0014's ``backfill_session_dept`` walks when
    it stamps ``Session.dept``, and it obeys the same rule: unanimous known
    sections resolve the code; a teacher whose sections span two departments, or
    who teaches nothing in this dataset at all (``t-joshi`` is the case in the
    fixture as it stands), resolves to ``""`` and is therefore denied by
    ``AppUser.can_view_department``. A teacher with no evidence stays unmapped;
    the alternative -- park everyone in one department -- would hand every
    seeded teacher the same read scope, which is worse than the empty value.

    `names` defaults to TEACHERS. Pure data in, pure data out: no DB, no
    defaults, no guessing.
    """
    dept_by_code = dict(SECTIONS if sections is None else sections)
    evidence: dict = {}
    for course in (COURSES if courses is None else courses):
        teacher = course[6]
        if not teacher:
            continue
        for section in course[4]:
            dept = dept_by_code.get(section)
            if dept:
                evidence.setdefault(teacher, set()).add(dept)
    out = {}
    for name in ((TEACHERS if teachers is None else teachers) if names is None else names):
        depts = evidence.get(name, set())
        out[name] = next(iter(depts)) if len(depts) == 1 else ""
    return out


def sessions_from_courses(courses=None, prefix="S") -> list[dict]:
    """Expand COURSES into per-section MOCK_SESSIONS payloads (1 row per section unless merged)."""
    out = []
    for idx, (code, name, dur, merged, sections, strength, teacher, rtype, wgroup) in enumerate(COURSES if courses is None else courses):
        if merged:
            # One session covering multiple sections, combined strength
            out.append({
                "id": f"{prefix}{idx+1:03d}",
                "course": name,
                "duration_min": dur,
                "is_merged": True,
                "section_ids": sections,
                "combined_strength": strength,
                "teacher_id": teacher,
                "required_room_type": rtype,
                "windows_group": wgroup,
            })
        else:
            # One session per section
            per_section_strength = strength // len(sections) if sections else strength
            for sec in sections:
                out.append({
                    "id": f"{prefix}{idx+1:03d}{sec[-1]}",
                    "course": name,
                    "duration_min": dur,
                    "is_merged": False,
                    "section_ids": [sec],
                    "combined_strength": per_section_strength,
                    "teacher_id": teacher,
                    "required_room_type": rtype,
                    "windows_group": wgroup,
                })
    return out


def change_requests_for_dept() -> list[dict]:
    """Sample teacher change requests for the department."""
    return [
        {"teacher": "t-rao", "proposed_day": 1, "proposed_start": "09:00", "proposed_duration": 90,
         "proposed_room": "R101", "reason": "department meeting on Monday", "status": "pending"},
        {"teacher": "t-iyer", "proposed_day": 2, "proposed_start": "11:00", "proposed_duration": 120,
         "proposed_room": "L201", "reason": "lab equipment shared with another section", "status": "pending"},
        {"teacher": "t-shah", "proposed_day": 0, "proposed_start": "08:00", "proposed_duration": 90,
         "proposed_room": "R102", "reason": "prefer morning slot", "status": "pending"},
    ]


if __name__ == "__main__":
    sessions = sessions_from_courses()
    print(f"Total sessions: {len(sessions)}")
    print(f"Rooms: {len(ROOMS)}")
    print(f"Sections: {len(SECTIONS)}")
    print(f"Teachers: {len(TEACHERS)}")
    print(f"Merged sessions: {sum(1 for s in sessions if s['is_merged'])}")
    # Quick stats
    theory = sum(1 for s in sessions if not s.get("required_room_type"))
    labs = sum(1 for s in sessions if s.get("required_room_type") == "lab")
    print(f"Theory sessions: {theory}, Lab sessions: {labs}")
    by_sem = {}
    for s in sessions:
        sec = s["section_ids"][0] if s["section_ids"] else "?"
        sem = {"A": "1st", "B": "3rd", "C": "5th"}.get(sec[0], "?")
        by_sem[sem] = by_sem.get(sem, 0) + 1
    print(f"By semester: {by_sem}")