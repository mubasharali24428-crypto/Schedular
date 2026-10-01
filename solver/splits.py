"""A2 P29 — solver-side split-template vocabulary (pure dicts; no Django).

Domain rule (AGENTS.md): splits (e.g. 3hr = 2+1 across days) are decided by
Admin/HOD input; the solver only places them. This module is the solver-side
vocabulary of named split policies as DATA; the admin UI that picks a template
per department is A3/A1 backlog (logged, never built here). Templates are in
HOURS, converted at apply time; unknown templates raise ContractError loudly.
"""

from __future__ import annotations

from solver.types import MAX_DURATION_MIN, SLOT_MIN, ContractError

# Named split policies in HOURS. "none" = single block, session unchanged.
SPLIT_TEMPLATES = {
    "none": [],
    "2+1": [2, 1],
    "1+2": [1, 2],
    "1+1+1": [1, 1, 1],
}

MIN_PART_MIN = 60


def templates_for(department=None):
    """The split vocabulary; `department` accepted for future per-dept pinning, ignored today."""
    return dict(SPLIT_TEMPLATES)


def apply_template(session, template_name, department=None):
    """Return a COPY of the frozen session with `parts` set from the template.

    Hours convert to minutes; parts must be >= 60 min on the 30-min grid and
    sum exactly to duration_min. "none" = unchanged; bad input -> ContractError.
    """
    if template_name not in SPLIT_TEMPLATES:
        raise ContractError("SplitTemplate", [f"unknown template {template_name!r}; expected one of {tuple(SPLIT_TEMPLATES)}"])
    hours = SPLIT_TEMPLATES[template_name]
    if not hours:
        return dict(session)
    duration = session["duration_min"]
    parts = [{"duration_min": h * 60, "day": None} for h in hours]
    problems = []
    if duration % SLOT_MIN:
        problems.append(f"duration_min {duration} is not on the {SLOT_MIN}-min grid")
    if any(not MIN_PART_MIN <= p["duration_min"] <= MAX_DURATION_MIN for p in parts):
        problems.append(f"each part must be {MIN_PART_MIN}-{MAX_DURATION_MIN} min")
    if sum(p["duration_min"] for p in parts) != duration:
        problems.append(f"parts sum to {sum(p['duration_min'] for p in parts)}, session duration_min is {duration}")
    if problems:
        raise ContractError("SplitTemplate", problems)
    applied = dict(session)
    applied["parts"] = parts
    return applied
