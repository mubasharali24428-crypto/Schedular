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
