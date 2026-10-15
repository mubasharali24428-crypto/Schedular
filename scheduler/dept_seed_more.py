"""ECE and MECH mock datasets (same shape as `dept_seed`, which holds CSE) for a 3-department pilot.

Data only. EVERY time window here is MOCK (`applies_to` carries the label) until official timings replace
it; room, section, teacher and session codes are unique across departments so all three load into one DB.
"""
from __future__ import annotations

from scheduler import dept_seed as cse

SEMESTER = cse.SEMESTER


def _rooms(prefix: str, dept: str) -> list[dict]:
    """3 theory rooms (100/80/60) + 3 labs (80/80/60) with the project's two MOCK lab-window groups."""
    labs = [{"days": [0, 1, 2, 3, 4], "start": "11:00", "end": "17:00", "applies_to": "MOCK:freshers"},
            {"days": [0, 1, 2, 3, 4], "start": "14:30", "end": "17:30", "applies_to": "MOCK:seniors"}]
    open_all = [{"days": [0, 1, 2, 3, 4], "start": "08:00", "end": "18:00", "applies_to": "MOCK:all"}]
    return ([{"id": f"{prefix}{101 + i}", "capacity": cap, "type": "theory", "home_dept": dept, "windows": open_all}
             for i, cap in enumerate((100, 80, 60))]
            + [{"id": f"{prefix}L{201 + i}", "capacity": cap, "type": "lab", "home_dept": dept, "windows": labs}
               for i, cap in enumerate((80, 80, 60))])


ECE = {
    "department": "ECE", "prefix": "E",
    "rooms": _rooms("E", "ECE"),
    "sections": [("EA1", "ECE"), ("EA2", "ECE"), ("EB1", "ECE"), ("EB2", "ECE"), ("EC1", "ECE"), ("EC2", "ECE")],
    "teachers": ["t-sen", "t-das", "t-reddy", "t-khan", "t-verma", "t-mishra", "t-pillai", "t-ghosh", "t-bhat", "t-roy"],
    # (code, name, duration_min, is_merged, sections, combined_strength, teacher, required_room_type, windows_group)
    "courses": [
        ("EC101", "Basic Electronics", 90, False, ["EA1", "EA2"], 120, "t-sen", None, None),
        ("EC102", "Circuit Theory", 60, False, ["EA1"], 60, "t-das", None, None),
        ("EC102", "Circuit Theory", 60, False, ["EA2"], 60, "t-reddy", None, None),
        ("HS101", "Communication Skills", 60, False, ["EA1", "EA2"], 120, "t-khan", None, None),
        ("MA101", "Calculus", 90, False, ["EA1", "EA2"], 120, "t-verma", None, None),
        ("EC101-LAB", "Electronics Lab", 120, False, ["EA1"], 60, "t-mishra", "lab", "freshers"),
        ("EC101-LAB", "Electronics Lab", 120, False, ["EA2"], 60, "t-pillai", "lab", "freshers"),
        ("PH101-LAB", "Physics Lab", 120, False, ["EA1"], 60, "t-ghosh", "lab", "freshers"),
        ("PH101-LAB", "Physics Lab", 120, False, ["EA2"], 60, "t-bhat", "lab", "freshers"),

        ("EC201", "Signals & Systems", 90, False, ["EB1", "EB2"], 120, "t-sen", None, None),
        ("EC202", "Digital Electronics", 90, False, ["EB1"], 60, "t-das", None, None),
        ("EC202", "Digital Electronics", 90, False, ["EB2"], 60, "t-reddy", None, None),
        ("EC203", "Analog Circuits", 90, False, ["EB1", "EB2"], 120, "t-khan", None, None),
        ("MA201", "Probability & Statistics", 60, False, ["EB1", "EB2"], 120, "t-verma", None, None),
        ("EC202-LAB", "Digital Electronics Lab", 120, False, ["EB1"], 60, "t-mishra", "lab", "seniors"),
        ("EC202-LAB", "Digital Electronics Lab", 120, False, ["EB2"], 60, "t-pillai", "lab", "seniors"),
        ("EC203-LAB", "Analog Circuits Lab", 120, False, ["EB1"], 60, "t-ghosh", "lab", "seniors"),
        ("EC203-LAB", "Analog Circuits Lab", 120, False, ["EB2"], 60, "t-bhat", "lab", "seniors"),

        ("EC301", "Communication Systems", 90, False, ["EC1"], 60, "t-sen", None, None),
        ("EC301", "Communication Systems", 90, False, ["EC2"], 60, "t-das", None, None),
        ("EC302", "Microprocessors", 90, False, ["EC1", "EC2"], 120, "t-reddy", None, None),
        ("EC303", "VLSI Design", 90, False, ["EC1"], 60, "t-khan", None, None),
        ("EC303", "VLSI Design", 90, False, ["EC2"], 60, "t-verma", None, None),
        ("EC304", "Wireless Communication (Elective)", 90, True, ["EC1", "EC2"], 72, "t-roy", None, None),
        ("EC302-LAB", "Microprocessor Lab", 120, False, ["EC1"], 60, "t-mishra", "lab", "seniors"),
        ("EC302-LAB", "Microprocessor Lab", 120, False, ["EC2"], 60, "t-pillai", "lab", "seniors"),
        ("EC304-LAB", "Communication Lab (Elective)", 120, False, ["EC1"], 40, "t-ghosh", "lab", "seniors"),
        ("EC304-LAB", "Communication Lab (Elective)", 120, False, ["EC2"], 40, "t-bhat", "lab", "seniors"),
    ],
}

MECH = {
    "department": "MECH", "prefix": "M",
    "rooms": _rooms("M", "MECH"),
    "sections": [("MA1", "MECH"), ("MA2", "MECH"), ("MB1", "MECH"), ("MB2", "MECH"), ("MC1", "MECH"), ("MC2", "MECH")],
    "teachers": ["t-sharma", "t-yadav", "t-chopra", "t-malik", "t-saxena", "t-kapoor", "t-bansal", "t-mehta",
                 "t-desai", "t-jain"],
    "courses": [
        ("ME101", "Engineering Mechanics", 90, False, ["MA1", "MA2"], 120, "t-sharma", None, None),
        ("ME102", "Engineering Drawing", 60, False, ["MA1"], 60, "t-yadav", None, None),
        ("ME102", "Engineering Drawing", 60, False, ["MA2"], 60, "t-chopra", None, None),
        ("HS101", "Communication Skills", 60, False, ["MA1", "MA2"], 120, "t-malik", None, None),
        ("MA101", "Calculus", 90, False, ["MA1", "MA2"], 120, "t-saxena", None, None),
        ("ME101-LAB", "Workshop Practice", 120, False, ["MA1"], 60, "t-kapoor", "lab", "freshers"),
        ("ME101-LAB", "Workshop Practice", 120, False, ["MA2"], 60, "t-bansal", "lab", "freshers"),
        ("PH101-LAB", "Physics Lab", 120, False, ["MA1"], 60, "t-mehta", "lab", "freshers"),
        ("PH101-LAB", "Physics Lab", 120, False, ["MA2"], 60, "t-desai", "lab", "freshers"),

        ("ME201", "Thermodynamics", 90, False, ["MB1", "MB2"], 120, "t-sharma", None, None),
        ("ME202", "Fluid Mechanics", 90, False, ["MB1"], 60, "t-yadav", None, None),
        ("ME202", "Fluid Mechanics", 90, False, ["MB2"], 60, "t-chopra", None, None),
        ("ME203", "Strength of Materials", 90, False, ["MB1", "MB2"], 120, "t-malik", None, None),
        ("MA201", "Probability & Statistics", 60, False, ["MB1", "MB2"], 120, "t-saxena", None, None),
        ("ME202-LAB", "Fluid Mechanics Lab", 120, False, ["MB1"], 60, "t-kapoor", "lab", "seniors"),
        ("ME202-LAB", "Fluid Mechanics Lab", 120, False, ["MB2"], 60, "t-bansal", "lab", "seniors"),
        ("ME203-LAB", "Materials Testing Lab", 120, False, ["MB1"], 60, "t-mehta", "lab", "seniors"),
        ("ME203-LAB", "Materials Testing Lab", 120, False, ["MB2"], 60, "t-desai", "lab", "seniors"),

        ("ME301", "Heat Transfer", 90, False, ["MC1"], 60, "t-sharma", None, None),
        ("ME301", "Heat Transfer", 90, False, ["MC2"], 60, "t-yadav", None, None),
        ("ME302", "Machine Design", 90, False, ["MC1", "MC2"], 120, "t-chopra", None, None),
        ("ME303", "Manufacturing Processes", 90, False, ["MC1"], 60, "t-malik", None, None),
        ("ME303", "Manufacturing Processes", 90, False, ["MC2"], 60, "t-saxena", None, None),
        ("ME304", "Robotics (Elective)", 90, True, ["MC1", "MC2"], 72, "t-jain", None, None),
        ("ME302-LAB", "CAD Lab", 120, False, ["MC1"], 60, "t-kapoor", "lab", "seniors"),
        ("ME302-LAB", "CAD Lab", 120, False, ["MC2"], 60, "t-bansal", "lab", "seniors"),
        ("ME304-LAB", "Robotics Lab (Elective)", 120, False, ["MC1"], 40, "t-mehta", "lab", "seniors"),
        ("ME304-LAB", "Robotics Lab (Elective)", 120, False, ["MC2"], 40, "t-desai", "lab", "seniors"),
    ],
}

CSE = {"department": cse.DEPARTMENT, "prefix": "S", "rooms": cse.ROOMS, "sections": cse.SECTIONS,
       "teachers": cse.TEACHERS, "courses": cse.COURSES}

DATASETS = {"CSE": CSE, "ECE": ECE, "MECH": MECH}
