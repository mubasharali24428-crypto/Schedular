"""P14 — bulk CSV rooms+windows import (default dry-run: report only, zero writes)."""
import csv
import re
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from scheduler.models import Room
from scheduler.models_audit import AuditLog, audit_entry
from scheduler.models_version import TimetableVersion
from scheduler.models_windows import RoomWindow

HEADER = ["room_id", "erp_id", "capacity", "type", "home_dept", "windows"]
DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
START, END, STEP = 8 * 60, 18 * 60, 30  # solver/grid.py: 08:00-18:00, 30-min slots
ROOM_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
SEG_RE = re.compile(r"^([A-Za-z]+)\s+(\d{2}):(\d{2})-(\d{2}):(\d{2})$")

def _mins(hh, mm):
    return int(hh) * 60 + int(mm) if 0 <= int(hh) <= 23 and 0 <= int(mm) <= 59 else None

def parse_windows(cell):
    """'MOCK:tag Day HH:MM-HH:MM|...' -> (label, [(day, start, end)]); ValueError(reason)."""
    head, sep, rest = (cell or "").strip().partition(" ")
    if not sep or not head.startswith(("MOCK:", "OFFICIAL:")):
        raise ValueError("windows must start with a MOCK: or OFFICIAL: label (never assumed)")
    out = []
    for seg in rest.split("|"):
        seg = seg.strip()
        m = SEG_RE.match(seg)
        s, e = (_mins(*m.groups()[1:3]), _mins(*m.groups()[3:5])) if m else (None, None)
        if not m or s is None or e is None:
            raise ValueError(f"bad window syntax {seg!r} (want 'Day HH:MM-HH:MM')")
        if m.group(1).lower() not in DAYS:
            raise ValueError(f"unknown day {m.group(1)!r}")
        if not (START <= s <= END and START <= e <= END) or s % STEP or e % STEP:
            raise ValueError(f"off-grid times {seg.split()[1]} (08:00-18:00, 30-min steps)")
        if e <= s:
            raise ValueError(f"end<=start in {seg!r}")
        out.append((DAYS[m.group(1).lower()], f"{m.group(2)}:{m.group(3)}", f"{m.group(4)}:{m.group(5)}"))
    return head, out

def validate_row(row, n):
    """CSV dict -> (parsed, '') or (None, reason); first failure wins, reasons never empty."""
    code = (row.get("room_id") or "").strip()
    if not ROOM_RE.match(code):
        return None, f"row {n} ({code or '?'}): unknown room_id format (letters/digits/_/-, max 32)"
    cap_raw = (row.get("capacity") or "").strip()
    if not cap_raw.isdigit() or int(cap_raw) < 1:
        return None, f"row {n} ({code}): bad capacity {cap_raw!r} (integer >= 1)"
    cap = int(cap_raw)
    if (row.get("type") or "").strip() not in ("theory", "lab"):
        return None, f"row {n} ({code}): bad type {(row.get('type') or '').strip()!r} (theory/lab only)"
    dept = (row.get("home_dept") or "").strip()
    if not dept:
        return None, f"row {n} ({code}): home_dept must be non-empty"
    if not (row.get("windows") or "").strip() and (row.get("type") or "").strip() == "theory":
        label, windows = None, []  # no windows = open all week (solver/windows.py); labs must still label theirs
    else:
        try:
            label, windows = parse_windows(row.get("windows"))
        except ValueError as exc:
            return None, f"row {n} ({code}): {exc}"
    return {"room_id": code, "erp_id": (row.get("erp_id") or "").strip() or None, "capacity": cap,
            "type": (row.get("type") or "").strip(), "home_dept": dept, "label": label, "windows": windows}, ""

class Command(BaseCommand):
    help = "Bulk import rooms + windows from CSV (default dry-run: report only, zero writes)."

    def add_arguments(self, parser):
        parser.add_argument("csv_path")
        parser.add_argument("--confirm", action="store_true", help="write validated rows")
        parser.add_argument("--allow-published", action="store_true")
        parser.add_argument("--actor", default="cli")  # 4.3: who drove the import

    def handle(self, *args, **opts):
        self.stdout.write("BACKUP REMINDER: dump the DB first, e.g. sqlite3 db.sqlite3 .dump > rooms_backup.sql")
        with open(opts["csv_path"], newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if reader.fieldnames != HEADER:
                raise CommandError(f"bad header {reader.fieldnames} (want {HEADER})")
            ok, bad = [], []
            for i, row in enumerate(reader, start=2):
                parsed, reason = validate_row(row, i)
                if reason:
                    bad.append(reason)
                    self.stdout.write(f"REJECT {reason}")
                else:
                    ok.append(parsed)
                    self.stdout.write(f"OK row {i} ({parsed['room_id']}): {len(parsed['windows'])} windows [{parsed['label'] or 'no windows: open all week'}]")
            self.stdout.write(f"{len(ok)} ok, {len(bad)} rejected of {len(ok) + len(bad)} rows")
        if not opts["confirm"]:
            return self.stdout.write("dry-run only — zero writes (re-run with --confirm to write)")
        # 4.3: the batch row, every entity write and its audit rows commit or
        # roll back together. Per-row atomic blocks leave a half-import behind
        # when a later row raises (and an unusable, unfinalized batch record).
        from scheduler.import_batch import begin, finalize, stamp
        with transaction.atomic():
            if (not opts["allow_published"]
                    and TimetableVersion.objects.select_for_update().filter(state="published").exists()):
                raise CommandError("refusing: a published version exists (re-run with --allow-published)")
            batch = begin("rooms", created_by=opts["actor"])
            for p in ok:
                prior = Room.objects.filter(code=p["room_id"]).first()
                before = None
                if prior is not None:
                    before = {"erp_id": prior.erp_id, "capacity": prior.capacity,
                              "type": prior.type, "home_dept": prior.home_dept,
                              "windows": [{"days": w.days, "start": w.start, "end": w.end,
                                           "applies_to": w.applies_to,
                                           "is_official": w.is_official, "source": w.source,
                                           "department": w.department, "semester": w.semester,
                                           "last_updated_by": w.last_updated_by}
                                          for w in prior.window_rows.all()]}
                room, _ = Room.objects.update_or_create(code=p["room_id"], defaults={"erp_id": p["erp_id"],
                    "capacity": p["capacity"], "type": p["type"], "home_dept": p["home_dept"]})
                stamp(batch, "Room", room.pk, "update" if before else "create", before)
                room.window_rows.all().delete()
                RoomWindow.objects.bulk_create(RoomWindow(room=room, days=[d], start=s, end=e,
                    applies_to=p["label"]) for d, s, e in p["windows"])
                AuditLog.objects.create(**audit_entry(actor="import_rooms", action="import", entity="Room",
                    entity_id=room.code, note=f"capacity={p['capacity']} type={p['type']} windows={len(p['windows'])} [{p['label']}]"))
            finalize(batch, len(ok), len(bad))
        self.stdout.write(self.style.SUCCESS(f"wrote {len(ok)} rooms, skipped {len(bad)} rejected (batch #{batch.pk})"))
