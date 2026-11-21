"""Template context processors.

`breadcrumbs` derives a simple trail from the request path with a small label
map, so every page gets consistent navigation without each view passing items.
Unknown segments are title-cased; the current page is not a link.
"""
from __future__ import annotations

_SEGMENT_LABELS = {
    "rooms": "Rooms", "sessions": "Sessions", "teachers": "Teachers",
    "requests": "Requests", "settings": "Settings", "people": "People & roles",
    "webhooks": "Webhooks", "tokens": "API tokens", "health": "System health",
    "audit": "Audit log", "import": "Import", "export": "Exports & feeds",
    "assistant": "Assistant", "timetable": "Timetable", "reschedule": "Reschedule",
    "notifications": "Notifications", "erp": "ERP drift", "proposals": "Proposals",
    "skills": "Skills", "mapping": "Column mapping", "batches": "Import batches",
}


def breadcrumbs(request):
    path = getattr(request, "path", "") or ""
    if path in ("/", ""):
        return {"breadcrumbs": []}
    crumbs = [{"label": "Dashboard", "url": "/"}]
    url = ""
    for segment in (p for p in path.split("/") if p):
        url += "/" + segment
        label = _SEGMENT_LABELS.get(segment.lower(), segment.replace("-", " ").title())
        crumbs.append({"label": label, "url": url + "/"})
    return {"breadcrumbs": crumbs}
