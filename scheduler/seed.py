"""A1 S7 — MOCK seed fixtures (freshers 11:00-14:00, seniors 14:30-17:30)."""
MOCK_ROOMS = [
    {"id": "R101", "erp_id": None, "capacity": 80, "type": "theory", "home_dept": "CSE",
     "windows": [{"days": [0, 1, 2, 3, 4], "start": "11:00", "end": "14:00", "applies_to": "MOCK:freshers"}]},
    {"id": "L201", "erp_id": None, "capacity": 40, "type": "lab", "home_dept": "CSE",
     "windows": [{"days": [0, 1, 2, 3, 4], "start": "14:30", "end": "17:30", "applies_to": "MOCK:seniors"}]},
]
MOCK_SESSIONS = [
    {"id": "S1", "course": "CS101", "duration_min": 90, "is_merged": False, "section_ids": ["A"], "combined_strength": 60,
     "teacher_id": "t-cse-1", "windows_group": "freshers", "dept": "CSE"},
    {"id": "S2", "course": "CS102-lab", "duration_min": 120, "is_merged": False, "section_ids": ["B"], "combined_strength": 30,
     "teacher_id": "t-cse-2", "required_room_type": "lab", "windows_group": "seniors", "dept": "CSE"},
]


def seed_contract_request() -> dict:
    return {"sessions": [dict(s) for s in MOCK_SESSIONS], "rooms": [dict(r) for r in MOCK_ROOMS], "change_requests": []}
