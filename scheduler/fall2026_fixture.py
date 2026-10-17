"""Fall 2026 mock dataset — the dated-recurrence fixture (MOCK ONLY; never production).

Pure data only (no Django imports): the seed command `seed_fall_2026` turns these
dicts into rows, and tests feed the same dicts straight into
`scheduler.recurrence` so the engine and the database can never disagree about
what the fixture is.

Two datasets, selected by term code:

* **main** (`fall-2026`) — 6 rooms, 6 classes + 4 labs, 9 weekly meetings,
  ~150 occurrences, 2 exceptions (1 cancelled, 1 moved), 2 one-time events and
  1 closure (Thanksgiving week). Zero conflicts, zero warnings — verified by
  `scheduler/test_fall2026_fixture.py`; this is what a demo login should show.
* **conflict** (`fall-2026-conflict`) — a deliberately broken mini-term with
  exactly one room conflict pair, one instructor conflict pair, one student
  conflict pair and one capacity warning, so the conflict UI has something real
  to render without touching the clean dataset.

Stable ids are the row keys: room codes `room-*`/`lab-*`, session codes
`class-*`/`lab-*-a`, the single term per dataset, e.g. `fall-2026`. `--reset`
deletes exactly these codes and nothing else.
"""
from __future__ import annotations

TIMEZONE = "America/Los_Angeles"

MAIN_TERM = {
    "code": "fall-2026",
    "name": "Fall 2026",
    "start_date": "2026-09-21",  # Monday
    "end_date": "2026-12-18",    # Friday; classes run through it
    "timezone": TIMEZONE,
}

CONFLICT_TERM = {
    "code": "fall-2026-conflict",
    "name": "Fall 2026 (Conflict Lab)",
    "start_date": "2026-09-21",
    "end_date": "2026-12-18",
    "timezone": TIMEZONE,
}

# --- rooms (shared by both datasets) ----------------------------------------
# code, name, type, capacity, home_dept, features
ROOMS = [
    {"code": "room-science-101", "name": "Science Building 101", "room_type": "theory",
     "capacity": 60, "home_dept": "CS", "features": ["projector", "whiteboard", "lectern mic"]},
    {"code": "room-science-202", "name": "Science Building 202", "room_type": "theory",
     "capacity": 45, "home_dept": "MATH", "features": ["projector", "whiteboard"]},
    {"code": "lab-computing-1", "name": "Computing Lab 1", "room_type": "lab",
     "capacity": 30, "home_dept": "CS", "features": ["workstations", "projector"]},
    {"code": "lab-computing-2", "name": "Computing Lab 2", "room_type": "lab",
     "capacity": 24, "home_dept": "CS", "features": ["workstations", "whiteboard"]},
    {"code": "lab-electronics-1", "name": "Electronics Lab 1", "room_type": "lab",
     "capacity": 20, "home_dept": "CS", "features": ["oscilloscopes", "soldering stations"]},
    {"code": "room-library-3", "name": "Library Study Room 3", "room_type": "meeting",
     "capacity": 12, "home_dept": "CS", "features": ["whiteboard", "display"]},
]
ROOM_CODES = [r["code"] for r in ROOMS]

# --- people ------------------------------------------------------------------
# Auth users; usernames are the stable ids. Passwords come from the
# SCHED_FIXTURE_PASSWORD env at seed time (unusable when unset).
AUTH_USERS = [
    {"username": "user-alex-morgan", "full_name": "Alex Morgan", "admin": True},
    {"username": "user-jordan-lee", "full_name": "Jordan Lee", "admin": False},
    {"username": "user-sam-patel", "full_name": "Sam Patel", "admin": False},
    {"username": "user-taylor-kim", "full_name": "Taylor Kim", "admin": False},
    {"username": "user-casey-rivera", "full_name": "Casey Rivera", "admin": False},
]
AUTH_USERNAMES = [u["username"] for u in AUTH_USERS]

# AppUser rows (portal profiles). `username` None = no portal account on purpose
# (Morgan Chen teaches but has no login — the fixture documents that `Session.teacher`
# is a name string, not a FK). erp_id is the stable `instructor-*`/`ERP-*` id;
# student AppUser.erp_id == Student.erp_id is what links a login to its student row.
APP_USERS = [
    {"name": "Alex Morgan", "role": "admin", "username": "user-alex-morgan",
     "erp_id": None, "department": ""},
    {"name": "Jordan Lee", "role": "teacher", "username": "user-jordan-lee",
     "erp_id": "instructor-jordan-lee", "department": "CS"},
    {"name": "Sam Patel", "role": "teacher", "username": "user-sam-patel",
     "erp_id": "instructor-sam-patel", "department": "ENG"},
    {"name": "Morgan Chen", "role": "teacher", "username": None,
     "erp_id": "instructor-morgan-chen", "department": "CS"},
    {"name": "Taylor Kim", "role": "student", "username": "user-taylor-kim",
     "erp_id": "ERP-2026-1001", "department": "CS"},
    {"name": "Casey Rivera", "role": "student", "username": "user-casey-rivera",
     "erp_id": "ERP-2026-1002", "department": "ENG"},
]

STUDENTS = [
    {"erp_id": "ERP-2026-1001", "roll_number": "2026-CS-1001", "name": "Taylor Kim",
     "email": "taylor.kim@example.edu", "department": "CS", "semester": "2026-FALL",
     "year": 2, "program": "BSc Computer Science",
     "section_ids": ["CS101-A", "CS205-A", "MATH220-A"]},
    {"erp_id": "ERP-2026-1002", "roll_number": "2026-ENG-1002", "name": "Casey Rivera",
     "email": "casey.rivera@example.edu", "department": "ENG", "semester": "2026-FALL",
     "year": 3, "program": "BA English",
     "section_ids": ["ENG150-A", "CS101-A", "MATH220-A"]},
]

# --- enrollments (the one source for both the DB rows and the engine inputs) --
# (student erp_id, section code, session code)
ENROLLMENTS = [
    ("ERP-2026-1001", "CS101-A", "class-cs101"),
    ("ERP-2026-1001", "CS101-A", "lab-cs101-a"),
    ("ERP-2026-1001", "CS205-A", "class-cs205"),
    ("ERP-2026-1001", "CS205-A", "lab-cs205-a"),
    ("ERP-2026-1001", "MATH220-A", "class-math220"),
    ("ERP-2026-1002", "ENG150-A", "class-eng150"),
    ("ERP-2026-1002", "ENG150-A", "lab-eng150-a"),
    ("ERP-2026-1002", "CS101-A", "class-cs101"),
    ("ERP-2026-1002", "MATH220-A", "class-math220"),
]
MAIN_SESSIONS = [
    {"code": "class-cs101", "course": "CS-101 Introduction to Programming", "duration_min": 75,
     "section": "CS101-A", "strength": 55, "room_type": "theory", "teacher": "Jordan Lee", "dept": "CS"},
    {"code": "lab-cs101-a", "course": "CS-101 Lab (Section A)", "duration_min": 90,
     "section": "CS101-A", "strength": 28, "room_type": "lab", "teacher": "Jordan Lee", "dept": "CS"},
    {"code": "class-cs205", "course": "CS-205 Databases", "duration_min": 75,
     "section": "CS205-A", "strength": 40, "room_type": "theory", "teacher": "Jordan Lee", "dept": "CS"},
    {"code": "lab-cs205-a", "course": "CS-205 Lab (Section A)", "duration_min": 90,
     "section": "CS205-A", "strength": 24, "room_type": "lab", "teacher": "Jordan Lee", "dept": "CS"},
    {"code": "class-eng150", "course": "ENG-150 Technical Writing", "duration_min": 90,
     "section": "ENG150-A", "strength": 38, "room_type": "theory", "teacher": "Sam Patel", "dept": "ENG"},
    {"code": "lab-eng150-a", "course": "ENG-150 Writing Lab (Section A)", "duration_min": 180,
     "section": "ENG150-A", "strength": 22, "room_type": "lab", "teacher": "Sam Patel", "dept": "ENG"},
    {"code": "class-math220", "course": "MATH-220 Linear Algebra", "duration_min": 75,
     "section": "MATH220-A", "strength": 35, "room_type": "theory", "teacher": "Sam Patel", "dept": "MATH"},
    {"code": "class-cs310", "course": "CS-310 Embedded Systems", "duration_min": 90,
     "section": "CS310-A", "strength": 25, "room_type": "theory", "teacher": "Morgan Chen", "dept": "CS"},
    {"code": "lab-cs310-a", "course": "CS-310 Embedded Lab (Section A)", "duration_min": 90,
     "section": "CS310-A", "strength": 16, "room_type": "lab", "teacher": "Morgan Chen", "dept": "CS"},
    {"code": "class-cs399", "course": "CS-399 Capstone Seminar", "duration_min": 90,
     "section": "CS399-A", "strength": 10, "room_type": "theory", "teacher": "Morgan Chen", "dept": "CS"},
]
MAIN_SESSION_CODES = [s["code"] for s in MAIN_SESSIONS]

# 9 weekly meetings over 10 sessions (CS-399 has no meeting yet — capstone, TBD).
# day numbers: 0=Mon..6=Sun, same convention as the solver grid.
MAIN_MEETINGS = [
    {"code": "meet-cs101-lecture", "session": "class-cs101", "room": "room-science-101",
     "days": [0, 2], "start": "09:00", "end": "10:15"},
    {"code": "meet-cs101-lab", "session": "lab-cs101-a", "room": "lab-computing-1",
     "days": [3], "start": "14:00", "end": "15:30"},
    {"code": "meet-cs205-lecture", "session": "class-cs205", "room": "room-science-101",
     "days": [1, 3], "start": "10:30", "end": "11:45"},
    {"code": "meet-cs205-lab", "session": "lab-cs205-a", "room": "lab-computing-1",
     "days": [4], "start": "13:00", "end": "14:30"},
    {"code": "meet-eng150-lecture", "session": "class-eng150", "room": "room-science-202",
     "days": [0], "start": "13:00", "end": "14:30"},
    {"code": "meet-eng150-lab", "session": "lab-eng150-a", "room": "lab-computing-1",
     "days": [2], "start": "13:00", "end": "16:00"},
    {"code": "meet-math220-lecture", "session": "class-math220", "room": "room-science-202",
     "days": [1, 3], "start": "09:00", "end": "10:15"},
    {"code": "meet-cs310-lecture", "session": "class-cs310", "room": "room-science-101",
     "days": [2], "start": "16:00", "end": "17:30"},
    {"code": "meet-cs310-lab", "session": "lab-cs310-a", "room": "lab-electronics-1",
     "days": [4], "start": "10:00", "end": "11:30"},
]

MAIN_EXCEPTIONS = [
    {"meeting": "meet-cs101-lecture", "date": "2026-10-12", "kind": "cancelled",
     "reason": "Instructor unavailable (conference travel)"},
    {"meeting": "meet-eng150-lab", "date": "2026-10-21", "kind": "moved",
     "new_room": "lab-computing-2", "reason": "Computing Lab 1 reserved for maintenance"},
]

MAIN_EVENTS = [
    {"code": "event-orientation-2026", "title": "Fall 2026 Orientation", "kind": "event",
     "start_date": "2026-09-18", "end_date": "2026-09-18", "all_day": False,
     "start": "10:00", "end": "12:00", "location": "Main Auditorium", "reason": ""},
    {"code": "event-midterm-review-2026", "title": "Midterm Review Session", "kind": "event",
     "start_date": "2026-10-26", "end_date": "2026-10-26", "all_day": False,
     "start": "16:00", "end": "18:00", "location": "Main Auditorium", "reason": ""},
    {"code": "closure-thanksgiving-2026", "title": "Thanksgiving Break", "kind": "closure",
     "start_date": "2026-11-23", "end_date": "2026-11-27", "all_day": True,
     "start": "", "end": "", "location": "",
     "reason": "Campus closed; no classes Monday-Friday."},
]

# --- conflict dataset (separate term; same users/rooms) ----------------------
CONFLICT_SESSIONS = [
    {"code": "class-cs101-conf", "course": "CS-101 Introduction to Programming (Conflict Demo)",
     "duration_min": 75, "section": "CS101-CONF", "strength": 66,  # > SCI-101 cap 60: capacity warning
     "room_type": "theory", "teacher": "Jordan Lee", "dept": "CS"},
    {"code": "class-cs205-conf", "course": "CS-205 Databases (Conflict Demo)",
     "duration_min": 75, "section": "CS205-CONF", "strength": 30,
     "room_type": "theory", "teacher": "Jordan Lee", "dept": "CS"},
    {"code": "class-math220-conf", "course": "MATH-220 Linear Algebra (Conflict Demo)",
     "duration_min": 75, "section": "MATH220-CONF", "strength": 28,
     "room_type": "theory", "teacher": "Sam Patel", "dept": "MATH"},
]
CONFLICT_SESSION_CODES = [s["code"] for s in CONFLICT_SESSIONS]

# All three collide on Mon 2026-09-21 09:00-10:15 (single occurrence each):
#   a-vs-c room (both SCI-101) | a-vs-b instructor (Jordan Lee) | a-vs-b student (Taylor Kim)
CONFLICT_MEETINGS = [
    {"code": "meet-conf-a", "session": "class-cs101-conf", "room": "room-science-101",
     "days": [0], "start": "09:00", "end": "10:15",
     "start_date": "2026-09-21", "end_date": "2026-09-25"},
    {"code": "meet-conf-b", "session": "class-cs205-conf", "room": "room-science-202",
     "days": [0], "start": "09:00", "end": "10:15",
     "start_date": "2026-09-21", "end_date": "2026-09-25"},
    {"code": "meet-conf-c", "session": "class-math220-conf", "room": "room-science-101",
     "days": [0], "start": "09:00", "end": "10:15",
     "start_date": "2026-09-21", "end_date": "2026-09-25"},
]

CONFLICT_ENROLLMENTS = [
    {"student": "ERP-2026-1001", "section": "CS101-CONF", "session": "class-cs101-conf"},
    {"student": "ERP-2026-1001", "section": "CS205-CONF", "session": "class-cs205-conf"},
]


def meetings_as_engine_dicts(term: dict, meetings_src) -> list:
    """Fixture rows -> the plain dicts `scheduler.recurrence` takes."""
    out = []
    for m in meetings_src:
        out.append({
            "id": m["code"],
            "session_id": m["session"],
            "room_id": m["room"],
            "days": list(m["days"]),
            "start": m["start"],
            "end": m["end"],
            "start_date": m.get("start_date", term["start_date"]),
            "end_date": m.get("end_date"),
            "timezone": term["timezone"],
        })
    return out


def _enrollments_map(rows) -> dict:
    out: dict = {}
    for student, _, session_code in rows:
        out.setdefault(student, []).append(session_code)
    return out


def main_engine_inputs() -> dict:
    """(term, meetings, exceptions, closures, sessions, rooms, enrollments) as plain dicts."""
    sessions = {
        s["code"]: {"teacher": s["teacher"], "strength": s["strength"]}
        for s in MAIN_SESSIONS
    }
    rooms = {r["code"]: {"capacity": r["capacity"], "name": r["name"]} for r in ROOMS}
    closures = [
        {"start_date": e["start_date"], "end_date": e["end_date"], "title": e["title"]}
        for e in MAIN_EVENTS if e["kind"] == "closure"
    ]
    exceptions = [
        {"meeting_id": e["meeting"], "date": e["date"], "kind": e["kind"],
         "new_date": e.get("new_date"), "new_day": e.get("new_day"),
         "new_start": e.get("new_start", ""), "new_end": e.get("new_end", ""),
         "new_room_id": e.get("new_room"), "reason": e.get("reason", "")}
        for e in MAIN_EXCEPTIONS
    ]
    return {
        "term": dict(MAIN_TERM),
        "meetings": meetings_as_engine_dicts(MAIN_TERM, MAIN_MEETINGS),
        "exceptions": exceptions,
        "closures": closures,
        "sessions": sessions,
        "rooms": rooms,
        "enrollments": _enrollments_map(ENROLLMENTS),
    }


def conflict_engine_inputs() -> dict:
    sessions = {
        s["code"]: {"teacher": s["teacher"], "strength": s["strength"]}
        for s in CONFLICT_SESSIONS
    }
    rooms = {r["code"]: {"capacity": r["capacity"], "name": r["name"]} for r in ROOMS}
    enrollments = {}
    for row in CONFLICT_ENROLLMENTS:
        enrollments.setdefault(row["student"], []).append(row["session"])
    return {
        "term": dict(CONFLICT_TERM),
        "meetings": meetings_as_engine_dicts(CONFLICT_TERM, CONFLICT_MEETINGS),
        "exceptions": [],
        "closures": [],
        "sessions": sessions,
        "rooms": rooms,
        "enrollments": enrollments,
    }
