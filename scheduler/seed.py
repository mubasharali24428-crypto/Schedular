"""A1 S7 — MOCK seed fixtures (freshers 11:00-14:00, seniors 14:30-17:30).

Also home to `seed_teacher_row` / `repair_teacher_row`, the seeded-teacher write
and repair shared by both seed commands. They live here (rather than in either
command) so there is ONE implementation both commands run — the AppUser half and
the Session half of the same lesson are one file: `get_or_create` never touches
an existing row, so a fixture change alone leaves a deployed DB broken forever.
Django is imported inside the function, which keeps this module importable
without a configured settings module — the fixtures above stay pure data.
"""
from __future__ import annotations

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
# P23 — second department (MECH) proving two depts coexist in one DB. Reuses the
# existing MOCK groups, so no import allow-list changes; MECH-C already exists
# in seed_mock's SECTIONS.
MOCK_MECH_ROOMS = [
    {"id": "MECH-R101", "erp_id": None, "capacity": 60, "type": "theory", "home_dept": "MECH",
     "windows": [{"days": [0, 1, 2, 3, 4], "start": "11:00", "end": "14:00", "applies_to": "MOCK:freshers"}]},
]
MOCK_MECH_SESSIONS = [
    {"id": "MECH-S1", "course": "ME101", "duration_min": 60, "is_merged": False, "section_ids": ["MECH-C"],
     "combined_strength": 40, "teacher_id": "t-mech-1", "windows_group": "freshers", "dept": "MECH"},
]


def seed_contract_request() -> dict:
    return {"sessions": [dict(s) for s in MOCK_SESSIONS], "rooms": [dict(r) for r in MOCK_ROOMS], "change_requests": []}


def seed_teacher_row(name: str, department: str, role: str = "teacher"):
    """Ensure one AppUser row named `name`, then repair it. -> (row, created)

    `get_or_create(name=name)` is not usable here and never was: `for_user` mints
    a SECOND row with the same name the first time a seeded teacher logs in, so
    any deployment with a logged-in seeded teacher holds two rows called "t-rao"
    and get_or_create raises MultipleObjectsReturned -- the seed crashes
    instead of repairing. First-by-pk-then-create handles every shape (no row,
    one row, or a legacy row sitting beside that teacher's lazy profile), and
    `repair_teacher_row` decides what may be filled or linked inside it.

    Seeded by name, never by user: the row belongs to the fixture, the account
    is what gets attached to it later, and this function never creates an
    account.
    """
    from scheduler.models_version import AppUser

    row = AppUser.objects.filter(name=name).order_by("pk").first()
    created = row is None
    if created:
        row = AppUser.objects.create(name=name, role=role, department=department)
    return row, created


def repair_teacher_row(name: str, department: str):
    """Repair the AppUser row(s) named `name` in place. -> (dept_fixed, user_linked)

    The AppUser counterpart of migration 0014's `backfill_session_dept` and of
    the `if not created:` repair branch the Session seeds carry. Two things, and
    both are deliberately one-directional:

    * `department` — filled only when it is EMPTY and the fixtures agree on
      exactly one department for this teacher (`department` is "" when they do
      not). An operator's own assignment is never overwritten and an
      undeterminable teacher is never given a stand-in, so this can only ever
      make a row visible to the department the fixture data already says the
      teacher belongs to — never widen a scope on a guess.

    * `user` link — an `auth.User` whose username is exactly `name` adopts the
      unlinked row (`user_id IS NULL`). Without this link a logged-in teacher is
      a different person to the product: `AppUser.for_user` mints a fresh
      profile carrying department="" for them, so the gate denies them
      everything. Skipped when the name is ambiguous (two unlinked rows) or
      when the account already points at some AppUser row, so no row is ever
      re-pointed from one account to another. No account is ever CREATED here:
      a seed that mints logins is a privilege decision, and this one is not
      entitled to make it.

    Returns False/False when there is nothing named `name` to repair.
    """
    from django.contrib.auth import get_user_model

    from scheduler.models_version import AppUser

    dept_fixed = user_linked = False
    rows = AppUser.objects.filter(name=name)
    if not rows.exists():
        return dept_fixed, user_linked

    account = get_user_model().objects.filter(username=name).first()
    if account is not None and not AppUser.objects.filter(user=account).exists():
        unlinked = [row for row in rows if row.user_id is None]
        if len(unlinked) == 1:
            unlinked[0].user = account
            unlinked[0].save(update_fields=["user"])
            user_linked = True

    if department:
        # Re-queried, not reused from `rows`: the row linked just above (or a
        # lazy profile a teacher already earned by logging in before the seed)
        # is the one `for_user` will hand the gate, so it is the one that needs
        # the department.
        for row in AppUser.objects.filter(name=name, department=""):
            row.department = department
            row.save(update_fields=["department"])
            dept_fixed = True
    return dept_fixed, user_linked
