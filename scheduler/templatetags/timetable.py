"""Presentation helpers for the existing week-grid dictionary contract."""
from django import template

register = template.Library()


@register.filter
def grid_rows(grid):
    rows = {index + 2: {"row": index + 2, "slot": slot, "blocks": []}
            for index, slot in enumerate(grid.get("slots", []))}
    for block in grid.get("blocks", []):
        row = block["row"]
        rows.setdefault(row, {"row": row, "slot": "", "blocks": []})["blocks"].append(block)
    for row in rows.values():
        row["blocks"].sort(key=lambda block: block["day"])
    return [rows[key] for key in sorted(rows)]


@register.filter
def day_labels(value):
    """[0, 2, 4] -> 'Mon, Wed, Fri' — tables must not print raw integers.

    Kept here rather than importing services.day_name: this module is loaded by
    every template, and presentation names belong next to the template that uses
    them. Unparsable entries are dropped, never guessed (same rule as services).
    """
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    try:
        items = list(value or [])
    except TypeError:
        return value
    out = [names[int(str(item).strip())] for item in items
           if str(item).strip().isdigit() and 0 <= int(str(item).strip()) <= 6]
    return ", ".join(out) or "—"


@register.filter
def held_count(row):
    """How many courses one teacher is qualified for (skills summary grid)."""
    return sum(1 for skill in (row.get("skills") or []) if skill.get("held"))


@register.filter
def dept_label(code):
    """CSE -> Computer Science — the readable half stays here, the code list
    comes from the database, so a picker cannot offer a department nobody seeds."""
    return {
        "CSE": "Computer Science", "ECE": "Electronics", "ME": "Mechanical",
        "MECH": "Mechanical", "CIVIL": "Civil",
    }.get(code, code)
