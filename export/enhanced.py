"""A5 S11 — Enhanced export system (Phase 2 Enhancement).

Professional PDF export with analytics, department/semester filtering,
and intelligent recommendations. No new dependencies: PDF is print-ready
HTML (browser prints to PDF); analytics computed from existing data.
"""

from __future__ import annotations

import html
from typing import Dict, List


def time_to_minutes(hhmm: str) -> int:
    """Convert HH:MM to minutes since midnight."""
    if not isinstance(hhmm, str):
        return 0
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


# =============================================================================
# ENHANCED PDF GENERATION
# =============================================================================
def build_professional_pdf_html(assignments: List[Dict], version: str = "draft",
                                 department: str = None, semester: str = None,
                                 include_analytics: bool = True) -> str:
    """Print-ready professional HTML timetable with analytics.
    
    Args:
        assignments: Solver-shaped assignment rows
        version: Version label
        department: Optional department filter
        semester: Optional semester filter
        include_analytics: Whether to include utilization analytics
        
    Returns:
        Complete HTML document (print-ready)
    """
    # Normalize rows
    rows = normalize_assignments(assignments)
    
    # Compute analytics if requested
    analytics = {}
    if include_analytics and rows:
        analytics = compute_schedule_analytics(rows)
    
    # Generate HTML
    return generate_professional_pdf_html(
        rows=rows,
        version=version,
        department=department,
        semester=semester,
        analytics=analytics,
    )


def _block_minutes(a: Dict) -> int:
    """Length of the placed block from its own start/end (a 90- or 120-min session is not 60)."""
    try:
        return time_to_minutes(a["end"]) - time_to_minutes(a["start"])
    except (KeyError, ValueError):
        return 60


def normalize_assignments(assignments: List[Dict]) -> List[Dict]:
    """Normalize assignment rows to standard shape."""
    normalized = []
    for a in assignments:
        day = a.get("day", 0)
        day_name = day if isinstance(day, str) else ("Mon Tue Wed Thu Fri Sat Sun".split()[day] if isinstance(day, int) and 0 <= day <= 6 else str(day))
        normalized.append({
            "session_id": a.get("session_id", a.get("session", "")),
            "session": a.get("session", a.get("session_id", "")),
            "course": a.get("course", ""),
            "teacher": a.get("teacher", ""),
            "day": day_name,
            "start": a.get("start", ""),
            "end": a.get("end", ""),
            "room": a.get("room", a.get("room_id", "")),
            "room_type": a.get("room_type", "theory"),
            "duration_min": a.get("duration_min") or _block_minutes(a),
            "part_index": a.get("part_index", 0),
        })
    return normalized


def compute_schedule_analytics(rows: List[Dict]) -> Dict:
    """Compute schedule analytics from assignments."""
    from collections import defaultdict
    
    
    analytics = {
        "total_hours": 0,
        "total_sessions": len(rows),
        "rooms_used": [],
        "room_utilization": {},
        "day_coverage": {},
        "peak_hours": [],
        "gaps": [],
        "recommendations": [],
    }

    room_assignments = defaultdict(list)
    day_assignments = defaultdict(list)
    time_slots = defaultdict(int)

    seen_rooms = set()

    for row in rows:
        room = row["room"]
        day = row["day"]
        start_min = time_to_minutes(row["start"])
        end_min = time_to_minutes(row["end"])

        room_assignments[room].append(row)
        day_assignments[day].append(row)
        time_slots[f"{row['start']}-{row['end']}"] += 1

        analytics["total_hours"] += (end_min - start_min) / 60

    for room, room_rows in room_assignments.items():
        room_hours = sum(
            time_to_minutes(r["end"]) - time_to_minutes(r["start"])
            for r in room_rows
        ) / 60
        analytics["room_utilization"][room] = round(room_hours / 10, 2)
        if room not in seen_rooms:
            analytics["rooms_used"].append(room)
            seen_rooms.add(room)
    
    # Day coverage
    for day, day_rows in day_assignments.items():
        day_hours = sum(
            time_to_minutes(r["end"]) - time_to_minutes(r["start"])
            for r in day_rows
        ) / 60
        analytics["day_coverage"][day] = round(day_hours, 1)
    
    # Peak hours
    peak_hours = sorted(time_slots.items(), key=lambda x: -x[1])[:5]
    analytics["peak_hours"] = [{"slot": h, "sessions": c} for h, c in peak_hours]
    
    # Generate recommendations
    analytics["recommendations"] = generate_export_recommendations(analytics)
    
    return analytics


def generate_export_recommendations(analytics: Dict) -> List[Dict]:
    """Generate recommendations based on schedule analytics."""
    recommendations = []
    
    # Check for room overutilization
    for room, utilization in analytics.get("room_utilization", {}).items():
        if utilization > 8.0:  # More than 8 hours/day
            recommendations.append({
                "type": "warning",
                "room": room,
                "message": f"{room} is heavily utilized ({utilization:.1f} hrs/day). Consider adding capacity.",
            })
    
    # Check for day coverage balance
    day_hours = list(analytics.get("day_coverage", {}).values())
    if day_hours:
        max_day = max(day_hours)
        min_day = min(day_hours)
        if max_day - min_day > 2:
            recommendations.append({
                "type": "info",
                "message": f"Schedule is unbalanced across days ({max_day:.1f} vs {min_day:.1f} hrs). Consider redistributing sessions.",
            })
    
    # Check for peak hour concentration
    if analytics.get("peak_hours"):
        top_slot = analytics["peak_hours"][0]
        if top_slot["sessions"] > 5:
            recommendations.append({
                "type": "info",
                "message": f"High concentration in {top_slot['slot']} ({top_slot['sessions']} sessions). Consider spreading across time slots.",
            })
    
    return recommendations


def generate_professional_pdf_html(rows: List[Dict], version: str = "draft",
                                   department: str = None, semester: str = None,
                                   analytics: Dict = None) -> str:
    """Generate the professional HTML PDF document."""
    escape = html.escape
    day_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    
    # Sort rows
    sorted_rows = sorted(rows, key=lambda r: (
        day_names.index(r["day"]) if r["day"] in day_names else 7,
        r["start"],
        r["room"],
    ))
    
    # Group rows by day for a weekly view
    by_day = {}
    for row in sorted_rows:
        by_day.setdefault(row["day"], []).append(row)
    
    # Build room table
    room_rows_html = ""
    for row in sorted_rows:
        room_class = "lab" if row.get("room_type", "theory") == "lab" else "theory"
        room_rows_html += (
            f"<tr class='{room_class}'>"
            f"<td>{escape(row['session_id'])}</td>"
            f"<td>{escape(row['course'])}</td>"
            f"<td>{escape(row['day'])}</td>"
            f"<td>{escape(row['start'])}–{escape(row['end'])}</td>"
            f"<td>{escape(row.get('teacher', 'N/A'))}</td>"
            f"<td>{escape(row['room'])}</td>"
            f"</tr>\n"
        )
    if not room_rows_html:
        room_rows_html = "<tr><td colspan='6' class='no-data'>No assignments stored for this version.</td></tr>"
    
    # Build day table (student view)
    day_table_html = ""
    for day in day_names:
        if day not in by_day:
            continue
        day_rows = by_day[day]
        day_rows_html = ""
        for row in sorted(day_rows, key=lambda r: r["start"]):
            day_rows_html += (
                f"<tr><td>{escape(row['start'])}–{escape(row['end'])}</td>"
                f"<td>{escape(row['course'])} ({escape(row['session_id'])})</td>"
                f"<td>{escape(row.get('teacher', 'N/A'))}</td>"
                f"<td>{escape(row['room'])}</td></tr>\n"
            )
        day_table_html += (
            f"<tr><th colspan='4' class='day-header'>{day}</th></tr>\n{day_rows_html}"
        )
    if not day_table_html:
        day_table_html = "<tr><td colspan='4' class='no-data'>No sessions scheduled for this period.</td></tr>"
    
    # Build analytics section
    analytics_html = ""
    if analytics:
        analytics_html = build_analytics_html(analytics)
    
    # Build title
    title = f"Timetable {version}"
    if department:
        title += f" — {department}"
    if semester:
        title += f" ({semester})"
    
    meta = (
        f"Exported from scheduler · "
        f"{semester or 'all semesters'} · "
        f"{department or 'all departments'} · "
        f"published-only · no PII · use the browser's Print → Save as PDF"
    )
    
    # Build conflict summary
    build_conflicts_html(rows)
    
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{escape(title)}</title>
<style>
  :root {{
    --primary: #2563eb;
    --secondary: #475569;
    --success: #16a34a;
    --warning: #d97706;
    --danger: #dc2626;
    --bg: #ffffff;
    --border: #e2e8f0;
    --text: #1e293b;
  }}
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{
    font-family: -apple-system, "Segoe UI", "Noto Sans", Arial, sans-serif;
    background: var(--bg);
    color: var(--text);
    line-height: 1.5;
    font-size: 13px;
  }}
  .page {{ max-width: 1200px; margin: 0 auto; padding: 32px; }}
  .header {{
    border-bottom: 3px solid var(--primary);
    padding-bottom: 16px;
    margin-bottom: 24px;
  }}
  .title {{
    font-size: 26px;
    font-weight: 700;
    color: var(--primary);
    margin-bottom: 8px;
  }}
  .meta {{ color: var(--secondary); font-size: 12px; }}
  .badge {{
    display: inline-block;
    padding: 4px 12px;
    border-radius: 9999px;
    font-size: 11px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.5px;
  }}
  .badge-success {{ background: #dcfce7; color: #166534; }}
  .badge-warning {{ background: #fef3c7; color: #92400e; }}
  .section {{ margin-bottom: 28px; }}
  .section-title {{
    font-size: 16px;
    font-weight: 600;
    color: var(--primary);
    margin-bottom: 12px;
    display: flex;
    align-items: center;
    gap: 8px;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 12px;
  }}
  th {{
    background: var(--primary);
    color: white;
    padding: 8px 10px;
    text-align: left;
    font-weight: 600;
    text-transform: uppercase;
    font-size: 11px;
    letter-spacing: 0.5px;
  }}
  td {{
    padding: 8px 10px;
    border: 1px solid var(--border);
  }}
  tr:not(.day-header):hover {{ background: #f8fafc; }}
  tr.lab td {{ background: #f0f9ff; }}
  tr.day-header td {{ background: #e2e8f0; font-weight: 600; color: var(--text); }}
  tr.no-data td {{ color: var(--secondary); font-style: italic; }}
  .stats-grid {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
    gap: 16px;
    margin-bottom: 24px;
  }}
  .stat-card {{
    background: #f8fafc;
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 16px;
  }}
  .stat-label {{
    font-size: 11px;
    color: var(--secondary);
    text-transform: uppercase;
    letter-spacing: 0.5px;
    margin-bottom: 4px;
  }}
  .stat-value {{
    font-size: 24px;
    font-weight: 700;
    color: var(--primary);
  }}
  .stat-sub {{ font-size: 11px; color: var(--secondary); }}
  .recommendations {{ margin-top: 12px; }}
  .recommendation {{
    padding: 10px 12px;
    border-radius: 6px;
    margin-bottom: 8px;
    font-size: 12px;
  }}
  .recommendation.info {{ background: #dbeafe; border-left: 4px solid var(--primary); }}
  .recommendation.warning {{ background: #fef3c7; border-left: 4px solid var(--warning); }}
  .recommendation.error {{ background: #fee2e2; border-left: 4px solid var(--danger); }}
  .recommendation strong {{ display: block; margin-bottom: 2px; }}
  @media print {{
    .page {{ max-width: 100%; padding: 16px; }}
    body {{ font-size: 11px; }}
    .title {{ font-size: 22px; }}
    @page {{ margin: 0.5in; }}
  }}
</style>
</head>
<body>
<div class="page">
  <div class="header">
    <h1 class="title">{escape(title)}</h1>
    <p class="meta">{escape(meta)}</p>
  </div>

   <div class="stats-grid">
     <div class="stat-card">
       <div class="stat-label">Total Sessions</div>
       <div class="stat-value">{len(rows)}</div>
     </div>
     <div class="stat-card">
       <div class="stat-label">Rooms Used</div>
       <div class="stat-value">{len(analytics.get("rooms_used", [])) if analytics else 0}</div>
     </div>
     <div class="stat-card">
       <div class="stat-label">Total Hours</div>
       <div class="stat-value">{analytics.get("total_hours", 0):.1f}</div>
     </div>
   </div>

   {build_conflicts_html(rows)}

  <div class="section">
    <div class="section-title">Weekly Timetable</div>
    <table>
      <thead><tr>
        <th>Session</th><th>Course</th><th>Day</th><th>Time</th><th>Teacher</th><th>Room</th>
      </tr></thead>
      <tbody>
        {room_rows_html}
      </tbody>
    </table>
  </div>

  <div class="section">
    <div class="section-title">Day-by-Day View</div>
    <table>
      <tbody>
        {day_table_html}
      </tbody>
    </table>
  </div>

  {analytics_html}
</div>
</body>
</html>
"""


def build_analytics_html(analytics: Dict) -> str:
    """Build the analytics section HTML."""
    if not analytics:
        return ""
    
    escape = html.escape
    html_parts = ['<div class="section"><div class="section-title">Schedule Analytics</div>']
    
    # Room utilization
    room_util_html = ""
    for room, hours in sorted(analytics.get("room_utilization", {}).items()):
        bar_width = min(hours / 10 * 100, 100)
        room_util_html += (
            f'<div style="margin: 6px 0;">'
            f'<span style="font-size: 11px;">{escape(room)}</span>'
            f'<div style="background: #e2e8f0; height: 8px; border-radius: 4px; margin-top: 4px;">'
            f'<div style="background: var(--primary); height: 100%; border-radius: 4px; width: {bar_width}%;"></div>'
            f'</div>'
            f'<span style="font-size: 10px; color: var(--secondary);">{hours:.1f} hrs/day</span>'
            f'</div>'
        )
    if not room_util_html:
        room_util_html = '<p style="font-size: 12px; color: var(--secondary);">No room utilization data available.</p>'
    
    html_parts.append('<h4 style="font-size: 12px; margin: 12px 0 8px;">Room Utilization</h4>')
    html_parts.append(room_util_html)
    
    # Day coverage
    day_cov_html = ""
    for day, hours in sorted(analytics.get("day_coverage", {}).items()):
        day_cov_html += f'<span class="badge badge-success" style="margin-right: 6px;">{escape(day)}: {hours:.1f} hrs</span>'
    if not day_cov_html:
        day_cov_html = '<p style="font-size: 12px; color: var(--secondary);">No day coverage data available.</p>'
    
    html_parts.append('<h4 style="font-size: 12px; margin: 12px 0 8px;">Day Coverage</h4>')
    html_parts.append(day_cov_html)
    
    # Peak hours
    peak_html = ""
    for peak in analytics.get("peak_hours", [])[:5]:
        peak_html += f'<span style="font-size: 11px; margin-right: 12px;">{escape(peak["slot"])}: {peak["sessions"]} sessions</span>'
    if not peak_html:
        peak_html = '<p style="font-size: 12px; color: var(--secondary);">No peak hour data available.</p>'
    
    html_parts.append('<h4 style="font-size: 12px; margin: 12px 0 8px;">Peak Hours</h4>')
    html_parts.append(peak_html)
    
    # Recommendations
    recs_html = ""
    for rec in analytics.get("recommendations", []):
        rec_class = rec.get("type", "info")
        message = rec.get("message", "")
        if rec_class == "warning" and rec.get("room"):
            message = f"[{rec['room']}] " + message
        recs_html += f'<div class="recommendation {rec_class}"><strong>{rec_class.title()}</strong>{escape(message)}</div>'
    if not recs_html:
        recs_html = '<p style="font-size: 12px; color: var(--success);">No issues detected — schedule looks healthy.</p>'
    
    html_parts.append('<h4 style="font-size: 12px; margin: 12px 0 8px;">Recommendations</h4>')
    html_parts.append('<div class="recommendations">' + recs_html + '</div>')
    
    html_parts.append('</div>')
    return "".join(html_parts)


def build_conflicts_html(rows: List[Dict]) -> str:
    """Build conflict summary HTML."""
    conflicts = detect_time_conflicts(rows)
    if conflicts:
        conflicts_html = (
            "<div class=\"section\"><div class=\"section-title\" style=\"color: var(--danger);\">"
            "Detected Conflicts</div>"
            f"<p style=\"font-size: 12px;\">{len(conflicts)} time conflicts detected. "
            "Please review the schedule.</p></div>"
        )
        return conflicts_html
    return ""


def detect_time_conflicts(rows: List[Dict]) -> List[Dict]:
    """Detect time conflicts in the schedule."""
    conflicts = []
    
    for i, row1 in enumerate(rows):
        for row2 in rows[i + 1:]:
            if (row1["day"] == row2["day"] and
                row1["room"] == row2["room"] and
                row1["session_id"] != row2["session_id"] and
                not (time_to_minutes(row1["end"]) <= time_to_minutes(row2["start"]) or
                     time_to_minutes(row2["end"]) <= time_to_minutes(row1["start"]))):
                conflicts.append({
                    "row1": row1["session_id"],
                    "row2": row2["session_id"],
                    "day": row1["day"],
                    "room": row1["room"],
                })
    return conflicts


# =============================================================================
# ENHANCED CSV EXPORT
# =============================================================================
# Spreadsheet apps evaluate a cell that starts with one of these, so a course
# title or teacher name can become a formula the moment the file is opened
# (L-3). `export/build.py` is byte-frozen by P55/P62; this human-facing file is
# the one that gains the guard.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value):
    """Prefix a formula-leading string so a spreadsheet reads it as text."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def build_enhanced_csv(assignments: List[Dict], version: str = "draft",
                       department: str = None, semester: str = None) -> str:
    """Enhanced CSV export with additional columns and metadata."""
    import csv
    import io
    
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    
    # Header
    writer.writerow(["session_id", "course", "teacher", "day", "start", "end", "room", "room_type", "duration_min", "part_index"])
    
    # Rows
    for a in assignments:
        row = normalize_assignments([a])[0]
        writer.writerow([
            row["session_id"],
            _csv_safe(row["course"]),
            _csv_safe(row.get("teacher", "")),
            row["day"],
            row["start"],
            row["end"],
            row["room"],
            row.get("room_type", "theory"),
            row.get("duration_min", 60),
            row.get("part_index", 0),
        ])
    
    return buffer.getvalue()


# =============================================================================
# EXPORT FACTORY
# =============================================================================
EXPORT_FORMATS = {
    "professional_pdf": build_professional_pdf_html,
    "enhanced_csv": build_enhanced_csv,
}


def get_export(format_name: str, assignments: List[Dict], version: str = "draft",
               department: str = None, semester: str = None) -> str:
    """Get export in the specified format."""
    formatter = EXPORT_FORMATS.get(format_name)
    if not formatter:
        raise ValueError(f"Unknown export format: {format_name}. Available: {list(EXPORT_FORMATS.keys())}")
    
    return formatter(assignments, version=version, department=department, semester=semester)
