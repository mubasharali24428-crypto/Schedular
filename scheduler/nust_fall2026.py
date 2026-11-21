"""Fall 2026 realistic university dataset (NUST-shaped), generated deterministically.

MOCK DATA ONLY. Nothing here is an official timetable.

Provenance, recorded so invented rows are never mistaken for facts:

* **Semester 1 and 2 course codes, titles and credit hours** come from the public
  NUST NBC "BS CS Study Plan" page (CS-110 3+1, MATH-101 3+0, MATH-161 3+0, HU-114
  3+0, CS-108 2+1, HU-131 0+1 / CS-220 3+1, CS-212 3+1, MATH-222 3+0, MATH-234 3+0,
  EE-223 2+1, HU-132 0+1). Semester 3-6 codes partly come from the same page.
* **Upper-semester titles** are HEC/NCEAC 2023 BS-computing core subjects with codes
  following the NUST EECS numbering convention — a plausible reconstruction, not a
  published scheme.
* **Instructors, rooms, capacities, timings and enrolments are invented.** No real
  academic is named as teaching anything; the person names are a generic pattern.

Why a generator rather than a hand-typed table: what matters for a scheduler is the
*shape* of a real department — credit hours -> lecture/lab blocks, section sizes,
shared freshman lectures, one teacher across sections — and that shape has to be
large enough to be adversarial. Hand-typing hundreds of rows would be neither
representative nor verifiable.

Merging is capacity-aware on purpose (`_merged_ok`): the solver reserves
combined_strength + 10%, so a merged lecture is only merged when a room of that
type can actually seat it. Getting this wrong is the classic way a demo dataset
becomes unsolvable.

Pure module: no DB, no Django. `manage.py seed_nust_fall2026` writes it, and
`rooms_csv()`/`sessions_csv()`/`teachers_csv()` emit pilot-format rows that the real
importers accept.
"""
from __future__ import annotations

SEMESTER = "2026-FALL"
TERM_CODE = "fall-2026"        # matches scheduler/fall2026_fixture.py MAIN_TERM
TERM_START = "2026-09-21"      # Monday
TERM_END = "2026-12-18"        # Friday
DAYS = [0, 1, 2, 3, 4]

DEPARTMENTS = ("CSE", "ECE")
SECTION_SIZE = 45              # a NUST-scale section, not a 200-seat mega-lecture
# A lab does not take the whole section at once: it runs as a batch. This is the
# difference between a dataset the solver can finish and 36 sessions that come
# back `unplaced_session` because no lab holds a 45-student block plus the
# solver's 10% reservation (found by publishing this dataset, not by reading it).
LAB_BATCH_SIZE = 30
SECTIONS_BY_GROUP = {1: 4, 2: 4, 3: 3, 4: 3, 5: 2, 6: 2}
TEACHERS_PER_DEPT = 12

# Capacity rule: a merged lecture only exists if strength + the solver's 10%
# reservation fits the biggest room of that type (`_merged_ok`).

FRESHERS, SENIORS = "freshers", "seniors"
LAB_OPEN, LAB_CLOSE = "11:00", "17:30"

# Credit hours -> weekly blocks on the 30-minute grid, inside duration_min 60-180.
THEORY_BLOCKS = {3: (90, 90), 2: (90, 60), 1: (60,)}
LAB_BLOCK = 120                # 1 lab hour = one 2-hour sitting, as departments run it

SCHEME: dict[str, list[tuple[str, str, int, int]]] = {
    # (code, title, lecture_hours, lab_hours)
    "CSE-1": [
        ("CS-110", "Fundamentals of Computer Programming", 3, 1),
        ("MATH-101", "Calculus & Analytical Geometry", 3, 0),
        ("MATH-161", "Discrete Mathematics", 3, 0),
        ("HU-114", "Functional English", 3, 0),
        ("CS-108", "Application of Information & Communication Technologies", 2, 1),
        ("HU-131", "Understanding of Quran-I", 0, 1),
    ],
    "CSE-2": [
        ("CS-220", "Database Systems", 3, 1),
        ("CS-212", "Object Oriented Programming", 3, 1),
        ("MATH-222", "Linear Algebra", 3, 0),
        ("MATH-234", "Multivariable Calculus", 3, 0),
        ("EE-223", "Digital Logic Design", 2, 1),
        ("HU-132", "Understanding of Quran-II", 0, 1),
    ],
    "CSE-3": [
        ("CS-301", "Data Structures & Algorithms", 3, 1),
        ("CS-353", "Microprocessors & Microcontrollers", 3, 1),
        ("CS-272", "Web Design & Development", 2, 1),
        ("MATH-361", "Numerical Analysis", 3, 0),
        ("CS-250", "Calculus Based Physics", 3, 0),
    ],
    "CSE-4": [
        ("CS-335", "Computer Organization & Assembly Language", 3, 1),
        ("CS-341", "Object Oriented Design & Analysis with UML", 3, 1),
        ("CS-205", "Operating Systems", 3, 1),
        ("CS-303", "Automata & Complexity Theory", 3, 0),
        ("CS-343", "Probability & Statistics", 3, 0),
    ],
    "CSE-5": [
        ("CS-402", "Database Systems Design & Implementation", 3, 1),
        ("CS-455", "Computer Networks", 3, 1),
        ("CS-451", "Principles of Compiler Design", 3, 1),
        ("CS-471", "Artificial Intelligence", 3, 0),
        ("SE-200", "Software Engineering Practice", 3, 0),
    ],
    "CSE-6": [
        ("CS-501", "Advanced Algorithms", 3, 0),
        ("CS-510", "Information Security", 3, 1),
        ("CS-520", "Machine Learning", 3, 1),
        ("CS-533", "Distributed Systems", 3, 1),
        ("CS-599", "Final Year Project-I", 0, 3),
    ],
    "ECE-1": [
        ("EL-101", "Circuit Analysis", 3, 1),
        ("EE-110", "Introduction to Computing", 2, 1),
        ("MATH-101", "Calculus & Analytical Geometry", 3, 0),
        ("PHY-100", "College Physics", 3, 0),
        ("HU-114", "Functional English", 3, 0),
    ],
    "ECE-3": [
        ("EE-215", "Electronic Devices & Circuits", 3, 1),
        ("EE-223", "Digital Logic Design", 3, 1),
        ("MATH-235", "Differential Equations", 3, 0),
        ("EE-347", "Signals & Systems", 3, 0),
    ],
    "ECE-5": [
        ("EE-431", "Communication Systems", 3, 1),
        ("EE-456", "Embedded Systems Design", 3, 1),
        ("EE-348", "Control Systems", 3, 0),
        ("EE-571", "Digital Signal Processing", 3, 1),
    ],
}

# Rooms a department keeps, plus the shared halls that carry combined freshman
# lectures. (capacity, count). Theory rooms are open all week (the importer's
# rule). Labs are split per window group: the rooms CSV format carries exactly one
# window label per row (`import_rooms.parse_windows` wants the label once at the
# cell start), so a lab that serves two groups cannot be expressed in one import
# row — importing the same room_id twice would delete the first row's windows.
# One group per lab is therefore the format-faithful shape.
DEPT_ROOMS = {
    "CSE": {
        "theory": [(60, 6), (80, 3), (50, 5)],
        "lab": {FRESHERS: [(36, 5)], SENIORS: [(36, 6), (50, 2)]},
    },
    "ECE": {
        "theory": [(60, 3), (50, 4)],
        "lab": {FRESHERS: [(36, 3)], SENIORS: [(36, 3), (50, 1)]},
    },
}
SHARED_HALLS = [
    {"id": "HALL-A", "capacity": 220, "type": "theory", "home_dept": "CSE", "windows": []},
    {"id": "HALL-B", "capacity": 220, "type": "theory", "home_dept": "CSE", "windows": []},
]

INVENTED_NAMES = [
    "Ayesha Siddiqui", "Bilal Ahmed", "Hina Raza", "Usman Tariq", "Sana Malik",
    "Kamran Yousaf", "Nadia Hussain", "Farhan Aslam", "Rabia Iqbal", "Zeeshan Haider",
    "Mehwish Khan", "Adnan Sheikh", "Saima Batool", "Tariq Mehmood", "Pervais Kaloo",
    "Zubair Anwar", "Sifrath Fatima", "Waqas Nadeem", "Shazia Parveen", "Junaid Siddique",
    "Nabil Chaudhry", "Arfeen Abbasi", "Bushra Anjum", "Salman Farooqi",
]


def teacher_ids(dept: str) -> list[str]:
    return [f"t-nu-{dept.lower()}-{i + 1:02d}" for i in range(TEACHERS_PER_DEPT)]


def teacher_rows() -> list[dict]:
    out = []
    for dept in DEPARTMENTS:
        handle = dept.lower()
        for i, tid in enumerate(teacher_ids(dept)):
            out.append({
                "id": tid,
                "name": INVENTED_NAMES[i % len(INVENTED_NAMES)],
                "department": dept,
                "email": f"{handle}{i + 1:02d}@nu.edu.pk",
            })
    return out


def section_code(dept: str, group: int, index: int) -> str:
    letter = {"CSE": "C", "ECE": "E", "ME": "M"}[dept]
    return f"{letter}{group}S{index}"


def section_rows() -> list[tuple[str, str]]:
    out = []
    for key in SCHEME:
        dept, group = key.split("-")
        if dept not in DEPARTMENTS:
            continue
        out += [(section_code(dept, group, i + 1), dept)
                for i in range(SECTIONS_BY_GROUP[int(group)])]
    return out


def room_rows() -> list[dict]:
    rooms = list(SHARED_HALLS)
    for dept in DEPARTMENTS:
        for block, (capacity, count) in enumerate(DEPT_ROOMS[dept]["theory"], start=1):
            for i in range(count):
                rooms.append({"id": f"{dept[:2]}T{block}{i + 1:02d}", "capacity": capacity,
                              "type": "theory", "home_dept": dept, "windows": []})
        for group, specs in DEPT_ROOMS[dept]["lab"].items():
            for block, (capacity, count) in enumerate(specs, start=1):
                for i in range(count):
                    suffix = "f" if group == FRESHERS else "s"
                    rooms.append({
                        "id": f"{dept[:2]}L{block}{i + 1:02d}{suffix}", "capacity": capacity,
                        "type": "lab", "home_dept": dept,
                        "windows": [{"days": list(DAYS), "start": LAB_OPEN, "end": LAB_CLOSE,
                                     "applies_to": f"MOCK:{group}"}],
                    })
    return rooms


def _largest(rooms: list[dict], kind: str) -> int:
    return max((r["capacity"] for r in rooms if r["type"] == kind), default=0)


def _merged_ok(strength: int, largest: int) -> bool:
    """Merge only when strength + the solver's 10% reservation still seats."""
    return bool(largest) and strength * 1.10 <= largest


def course_sessions(key: str, rooms: list[dict]) -> list[dict]:
    dept, group_str = key.split("-")
    group = int(group_str)
    codes = [section_code(dept, group, i + 1) for i in range(SECTIONS_BY_GROUP[group])]
    strength = SECTION_SIZE * len(codes)
    group_name = FRESHERS if group <= 2 else SENIORS
    handles = teacher_ids(dept)
    largest_theory = _largest(rooms, "theory")
    out: list[dict] = []
    for offset, (code, title, lec, lab) in enumerate(SCHEME[key]):
        # Common courses (HU-*, shared MATH-*) are the ones a department really
        # combines into one lecture; everything else stays per-section.
        common = bool(lec) and (
            code.startswith(("HU-", "MGT-", "TH-")) or code in ("MATH-101", "MATH-222"))
        # Step 5 over 12 handles keeps two courses from sharing the same block
        # index on the same teacher, which is what a real department avoids.
        teacher = handles[(offset * 5 + group * 2) % len(handles)]
        if common and _merged_ok(strength, largest_theory):
            for block, minutes in enumerate(THEORY_BLOCKS[lec]):
                out.append(_session(
                    f"{dept}{group}{_plain(code)}L{block}", f"{code} {title}", minutes,
                    True, codes, strength, teacher, "theory", None))
        elif lec:
            for block, minutes in enumerate(THEORY_BLOCKS[lec]):
                for sec in codes:
                    out.append(_session(
                        f"{dept}{group}{_plain(code)}L{block}{sec}", f"{code} {title}",
                        minutes, False, [sec], SECTION_SIZE, teacher, "theory", None))
        if lab:
            lab_teacher = handles[(offset * 5 + group * 2 + 1) % len(handles)]
            for sec in codes:
                out.append(_session(
                    f"{dept}{group}{_plain(code)}B{sec}", f"{code} Lab {title}", LAB_BLOCK,
                    False, [sec], LAB_BATCH_SIZE, lab_teacher, "lab", f"MOCK:{group_name}"))
    return out


def _plain(code: str) -> str:
    return code.replace("-", "")


def _session(sid, course, minutes, merged, sections, strength, teacher, kind, window) -> dict:
    return {"id": sid, "course": course, "duration_min": minutes, "is_merged": merged,
            "section_ids": sections, "combined_strength": strength, "teacher": teacher,
            "required_room_type": kind, "windows_group": window}


def build() -> dict:
    rooms = room_rows()
    sessions: list[dict] = []
    for key in SCHEME:
        if key.split("-")[0] in DEPARTMENTS:
            sessions += course_sessions(key, rooms)
    return {"rooms": rooms, "teachers": teacher_rows(), "sections": section_rows(),
            "sessions": sessions}


# --- Pilot-format CSV rows (byte-compatible with docs/pilot_data_request.md) ---

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _windows_cell(windows: list[dict]) -> str:
    """Rows -> the importer's grammar: label once at the start, then Day HH:MM-HH:MM."""
    if not windows:
        return ""
    label = windows[0]["applies_to"]
    segments = [f"{DAY_NAMES[day]} {w['start']}-{w['end']}"
                for w in windows for day in w["days"]]
    return f"{label} {'|'.join(segments)}"


def rooms_csv() -> list[dict]:
    return [{"room_id": r["id"], "erp_id": "", "capacity": r["capacity"], "type": r["type"],
             "home_dept": r["home_dept"], "windows": _windows_cell(r["windows"])}
            for r in room_rows()]


def sessions_csv() -> list[dict]:
    return [{"session_id": s["id"], "course": s["course"], "duration_min": s["duration_min"],
             "teacher": s["teacher"], "section_ids": ";".join(s["section_ids"]),
             "combined_strength": s["combined_strength"],
             "is_merged": "true" if s["is_merged"] else "false",
             "required_room_type": s["required_room_type"] or "",
             "windows_group": s["windows_group"] or ""}
            for s in build()["sessions"]]


def teachers_csv() -> list[dict]:
    return [{"teacher_id": t["id"], "name": t["name"], "department": t["department"],
             "email": t["email"]} for t in teacher_rows()]
