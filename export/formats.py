"""A5 export formats (S11 backlog: PDF and ICS were honest stubs until now).

`build()` / `to_csv()` in export/build.py stay exactly as A5 S6 shipped them —
the helpers below only shape what the views hand them. No new dependencies (new
libs need an A0 sign): the PDF is a print-ready HTML document (browsers print it
to PDF; a binary PDF writer would need a library), and ICS is written by hand to
RFC 5545.

Every function here is a pure function of its arguments — no Django, no solver
import, no I/O — so tests_e2e can exercise it with plain fixture rows.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

DAY_INDEX = {"Mon": 0, "Tue": 1, "Wed": 2, "Thu": 3, "Fri": 4, "Sat": 5, "Sun": 6}


def _row(row: dict) -> dict:
    """Accept either row shape: build()'s {session, room} or the solver's
    {session_id, room_id}; normalize to {session, room} with a day NAME."""
    day = row.get("day", 0)
    day_name = day if isinstance(day, str) else ("Mon Tue Wed Thu Fri Sat Sun".split()[day] if 0 <= day <= 6 else str(day))
    return {
        "session": row.get("session", row.get("session_id", "")),
        "day": day_name,
        "start": row["start"],
        "end": row["end"],
        "room": row.get("room", row.get("room_id", "")),
    }

# RRULE 5.x maps a weekday to the Monday of its week. ICS exports are weekly
# recurring events with no end date (COUNT is unknown for a timetable); the
# consumer (Google Calendar/Outlook) deletes the whole series in one action.
_WEEK_ONE_MONDAY = date(2026, 8, 3)  # a real Monday; anchors the recurring week


def _ics_stamp(day_name: str, hhmm: str) -> str:
    """`("Mon", "11:00")` -> `20260803T110000` (floating local time, UTC-free)."""
    hours, minutes = hhmm.split(":")
    day = _WEEK_ONE_MONDAY + timedelta(days=DAY_INDEX[day_name])
    return f"{day:%Y%m%d}T{int(hours):02d}{int(minutes):02d}00"


def _escape_ics(text: str) -> str:
    """RFC 5545 §3.3.11 TEXT escaping."""
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_ics(assignments: list, version: str = "draft") -> str:
    """RFC 5545 VCALENDAR: one weekly-recurring VEVENT per placed block."""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//scheduler//timetable export//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:" + _escape_ics(f"Timetable {version}"),
    ]
    for index, raw in enumerate(assignments, start=1):
        row = _row(raw)
        day = row["day"]
        lines += [
            "BEGIN:VEVENT",
            f"UID:timetable-{_escape_ics(version)}-{index}@scheduler.local",
            "DTSTAMP:" + _ics_stamp(day, row["start"]),
            f"SUMMARY:{_escape_ics(str(row['session']))}",
            f"LOCATION:{_escape_ics(str(row['room']))}",
            "DTSTART:" + _ics_stamp(day, row["start"]),
            "DTEND:" + _ics_stamp(day, row["end"]),
            "RRULE:FREQ=WEEKLY",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def build_pdf_html(assignments: list, version: str = "draft") -> str:
    """Print-ready HTML timetable. No binary writer (no A0 library sign); any
    browser prints this to PDF with zero page chrome via `@media print` CSS."""
    escape = html.escape

    def _cell_class(room: str) -> str:
        return "lab" if "L" == room[:1].upper() else "theory"

    rows = ""
    normalized = [_row(r) for r in assignments]
    for row in sorted(normalized, key=lambda r: (DAY_INDEX.get(r["day"], 9), r["start"], r["room"])):
        rows += (
            f"<tr><td>{escape(row['session'])}</td>"
            f"<td>{escape(row['day'])}</td>"
            f"<td>{escape(row['start'])}–{escape(row['end'])}</td>"
            f"<td class='{_cell_class(row['room'])}'>{escape(row['room'])}</td></tr>\n"
        )
    if not rows:
        rows = "<tr><td colspan='4'>No assignments stored for this version.</td></tr>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Timetable {escape(version)}</title>
<style>
  body {{ font-family: -apple-system, "Segoe UI", Arial, sans-serif; margin: 24px; color: #111; }}
  h1 {{ font-size: 18px; margin: 0 0 4px; }}
  p.meta {{ color: #555; font-size: 12px; margin: 0 0 16px; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 12px; }}
  th, td {{ border: 1px solid #999; padding: 6px 8px; text-align: left; }}
  th {{ background: #eee; }}
  td.lab {{ background: #f3f4f6; }}
  @media print {{
    body {{ margin: 0; }}
    thead {{ display: table-header-group; }}
    tr {{ break-inside: avoid; }}
    a {{ text-decoration: none; color: inherit; }}
  }}
</style>
</head>
<body>
<h1>Weekly Timetable — {escape(version)}</h1>
<p class="meta">Exported from scheduler · published-only · no PII · use the browser's Print → Save as PDF</p>
<table>
<thead><tr><th>Session</th><th>Day</th><th>Time</th><th>Room</th></tr></thead>
<tbody>
{rows}</tbody>
</table>
</body>
</html>
"""


def excel_safe_csv(csv_text: str) -> str:
    """L-3 companion: the same CSV with formula-leading cells read as text.

    `to_csv` bytes stay frozen for machines (P55/P62); this re-writes them cell by
    cell through the enhanced export's `_csv_safe`, so a human opening the file in a
    spreadsheet never evaluates `=`, `+`, `-`, `@`, tab or CR at the start of a cell.
    """
    import csv
    import io

    from export.enhanced import _csv_safe

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for row in csv.reader(io.StringIO(csv_text)):
        writer.writerow([_csv_safe(cell) for cell in row])
    return buffer.getvalue()
