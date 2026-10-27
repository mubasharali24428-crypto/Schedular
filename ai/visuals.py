"""Engine output -> chart spec. Pure, no DB, no rendering.

The solver owns the math; this module only reshapes results the engine has
ALREADY produced into a small, JSON-serialisable "spec" the template layer
draws as inline SVG/CSS. The assistant never computes a schedule here — it can
only visualise what the engine returned. Specs are deliberately dumb data so
both the in-chat attachment and the download view render the same thing.

Spec shapes:
  bar   {"kind":"bar","title","subtitle","unit","rows":[{"label","value",
         "display","pct"}]}
  grid  {"kind":"grid","title","subtitle","grid":<build_weekgrid result>}
  stat  {"kind":"stat","title","subtitle","stats":[{"label","value"}],
         "rows":[...]}            # rows optional (per-room breakdown bar)
"""
from __future__ import annotations

import re

DEFAULT_BAR_LIMIT = 15

# In-chat intent: the agent only visualises on an explicit ask, and the DATA
# always comes from the engine (see views_ui_assistant._visual_spec) — the
# model never invents numbers here.
_VISUAL_VERBS = ("chart", "visualis", "visualiz", "graph", "plot", "draw",
                 "show me", "diagram")
_VISUAL_TOPICS = (
    ("clashes", ("clash", "conflict", "double-book", "overlap")),
    ("capacity", ("capacity", "empty seat", "waste", "balance", "free seat")),
    ("utilisation", ("utilis", "utiliz", "occupan", "load", "usage")),
    ("grid", ("week grid", "grid", "timetable", "schedule view")),
)


def detect_visual_intent(text: str) -> str | None:
    """Return the visual kind the user asked for, or None. Needs both a
    visualise verb and a topic so ordinary scheduling chat is untouched."""
    low = (text or "").lower()
    if not any(verb in low for verb in _VISUAL_VERBS):
        return None
    for kind, words in _VISUAL_TOPICS:
        if any(word in low for word in words):
            return kind
    return None


_THRESHOLD = re.compile(
    r"(under|below|less than|at most|over|above|more than|at least)\s+(\d{1,3})\s*%?",
    re.IGNORECASE)
_MAX_WORDS = {"under", "below", "less than", "at most"}


def parse_threshold(text: str):
    """Extract a utilisation threshold from a request, e.g. 'rooms under 50%'
    -> {'op': 'max', 'value': 50}. Returns None when there is none."""
    match = _THRESHOLD.search(text or "")
    if not match:
        return None
    op = "max" if match.group(1).lower() in _MAX_WORDS else "min"
    return {"op": op, "value": int(match.group(2))}


# (kind, label) for the in-chat Visualise toolbar.
VISUAL_TOPICS_KINDS = [
    ("utilisation", "Utilisation"),
    ("capacity", "Capacity"),
    ("grid", "Week grid"),
    ("clashes", "Clashes"),
]



def _hm(value: str) -> int:
    """'HH:MM' -> minutes since midnight."""
    hours, _, minutes = value.partition(":")
    return int(hours) * 60 + int(minutes or 0)


def utilisation_chart(util: dict, summary: dict, *, limit: int = DEFAULT_BAR_LIMIT,
                      names: dict | None = None, max_pct=None, min_pct=None) -> dict:
    """Per-room utilisation % as a descending bar chart, capped to the top
    `limit` rooms so a large faculty stays readable. `util` is
    solver.util.utilization(); `summary` is solver.util.summary(). Optional
    max_pct/min_pct filter rows (from a natural-language request such as
    "rooms under 50% used")."""
    rows = sorted(({"room": room, "pct": round(v["pct"], 1)} for room, v in util.items()),
                  key=lambda row: (-row["pct"], row["room"]))
    note = ""
    if max_pct is not None:
        rows = [r for r in rows if r["pct"] < max_pct]
        note = f" · under {max_pct}%"
    if min_pct is not None:
        rows = [r for r in rows if r["pct"] >= min_pct]
        note = f" · at least {min_pct}%"
    total = len(rows)
    shown = rows[:limit] if limit else rows
    return {
        "kind": "bar",
        "title": "Room utilisation",
        "subtitle": (f"{summary['rooms_used']} of {len(util)} rooms in use · "
                     f"mean {summary['mean_pct']:.0f}%{note}"),
        "unit": "%",
        "rows": [
            {"label": (names or {}).get(r["room"]) or r["room"],
             "value": r["pct"], "display": f"{r['pct']}%", "pct": r["pct"]}
            for r in shown],
        "total": total, "shown": len(shown),
    }


def capacity_chart(report: dict, *, limit: int = DEFAULT_BAR_LIMIT) -> dict:
    """Empty-seat share per room from analytics.utilization_report(): the
    complement of utilisation, so it answers "where is capacity wasted?".
    report["rooms"] rows are {room, type, minutes, pct}."""
    rooms = report.get("rooms") or []
    rows = [{"label": r["room"], "value": round(100 - r["pct"], 1),
             "display": f"{100 - r['pct']}% empty", "pct": round(100 - r["pct"], 1)}
            for r in rooms]
    rows.sort(key=lambda row: (-row["value"], row["label"]))
    total = len(rows)
    shown = rows[:limit] if limit else rows
    return {
        "kind": "bar",
        "title": "Capacity balance",
        "subtitle": f"Overall use {report.get('overall_pct', 0)}% · "
                    f"{total} rooms",
        "unit": "%",
        "rows": shown, "total": total, "shown": len(shown),
    }


def weekgrid_visual(grid: dict, *, title: str = "Week grid", subtitle: str = "") -> dict:
    """Pass the engine's build_weekgrid result straight through as a grid spec."""
    return {"kind": "grid", "title": title, "subtitle": subtitle, "grid": grid}


def find_clashes(rows) -> list[dict]:
    """Room double-bookings in a set of placed blocks. rows are dicts with
    room_id, day, start, end, session_id. Returns one entry per overlapping
    pair. A correctly solved/published week yields [] — that is a real,
    honest result, not an error."""
    by_slot: dict[tuple, list] = {}
    for r in rows:
        by_slot.setdefault((r["room_id"], r["day"]), []).append(r)
    clashes = []
    for (room, day), blocks in by_slot.items():
        ordered = sorted(blocks, key=lambda b: _hm(b["start"]))
        for i, a in enumerate(ordered):
            for b in ordered[i + 1:]:
                if _hm(b["start"]) < _hm(a["end"]):
                    clashes.append({"room": room, "day": day,
                                    "a": a["session_id"], "b": b["session_id"]})
                else:
                    break
    return clashes


def clash_chart(rows, *, unassigned: int = 0, label: str = "") -> dict:
    """Clash summary stat panel: number of double-bookings, rooms affected,
    and unplaced sessions. `rows` are placed blocks (see find_clashes)."""
    clashes = find_clashes(rows)
    rooms = sorted({c["room"] for c in clashes})
    per_room = {}
    for c in clashes:
        per_room[c["room"]] = per_room.get(c["room"], 0) + 1
    breakdown = [{"label": room, "value": n, "display": f"{n} clash", "pct": 100.0}
                 for room, n in sorted(per_room.items(), key=lambda kv: (-kv[1], kv[0]))]
    return {
        "kind": "stat",
        "title": "Clash summary",
        "subtitle": label,
        "stats": [
            {"label": "Double-bookings", "value": str(len(clashes))},
            {"label": "Rooms affected", "value": str(len(rooms))},
            {"label": "Sessions unplaced", "value": str(unassigned)},
        ],
        "rows": breakdown[:DEFAULT_BAR_LIMIT],
        "total": len(clashes), "shown": len(breakdown[:DEFAULT_BAR_LIMIT]),
    }


# --- emitters: spec -> a concrete artefact (SVG string / CSV string) ---------
# Pure so the in-chat visual and the download endpoint render identically and
# both are unit-testable without a browser.

def _esc(text) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def spec_to_svg(spec: dict) -> str:
    """Bar/stat spec -> a standalone SVG document. Grid specs have no SVG form
    here (they render as the HTML week-grid); callers export those as CSV."""
    if spec["kind"] == "grid":
        raise ValueError("grid specs render as HTML; use spec_to_csv to export")
    rows = spec.get("rows") or []
    stats = spec.get("stats") or []
    row_h, top, width = 26, 64, 520
    label_w, bar_max = 150, 300
    body_h = max(len(rows), 1) * row_h
    stat_h = len(stats) * 20
    height = top + body_h + stat_h + 20
    max_value = max([r["value"] for r in rows] + [1])
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="system-ui, sans-serif">',
        f'<rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="16" y="28" font-size="16" font-weight="600" fill="#111827">'
        f'{_esc(spec["title"])}</text>',
        f'<text x="16" y="46" font-size="11" fill="#6b7280">'
        f'{_esc(spec.get("subtitle", ""))}</text>',
    ]
    y = top
    for r in rows:
        bar_w = int(bar_max * (r["value"] / max_value)) if max_value else 0
        parts.append(f'<text x="16" y="{y + 15}" font-size="11" fill="#374151">'
                     f'{_esc(r["label"])[:22]}</text>')
        parts.append(f'<rect x="{label_w}" y="{y + 4}" width="{bar_w}" height="16" '
                     f'rx="3" fill="#4f6ef7"/>')
        parts.append(f'<text x="{label_w + bar_w + 6}" y="{y + 16}" font-size="11" '
                     f'fill="#111827">{_esc(r["display"])}</text>')
        y += row_h
    for s in stats:
        parts.append(f'<text x="16" y="{y + 14}" font-size="12" fill="#374151">'
                     f'{_esc(s["label"])}:</text>')
        parts.append(f'<text x="220" y="{y + 14}" font-size="12" font-weight="600" '
                     f'fill="#111827">{_esc(s["value"])}</text>')
        y += 20
    parts.append("</svg>")
    return "\n".join(parts)


def spec_to_csv(spec: dict) -> str:
    """Any spec -> CSV. bar/stat export their rows (+ stat lines); grid exports
    the placed blocks."""
    lines = ["label,value,display"]
    if spec["kind"] == "grid":
        lines = ["day,start_slot,span,title,subtitle,kind"]
        for b in spec["grid"].get("blocks", []):
            lines.append(",".join(_esc(x) for x in
                                  (b["day"], b["row"], b["span"], b["title"],
                                   b.get("subtitle", ""), b.get("kind", ""))))
        return "\n".join(lines) + "\n"
    for s in spec.get("stats", []):
        lines.append(",".join(_esc(x) for x in (s["label"], s["value"], "")))
    for r in spec.get("rows", []):
        lines.append(",".join(_esc(x) for x in (r["label"], r["value"], r["display"])))
    return "\n".join(lines) + "\n"

