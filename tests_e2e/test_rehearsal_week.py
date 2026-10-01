"""A5 P18 — pilot-shaped rehearsal: inline CSVs → import → publish → CSV/ICS export.

Hermetic by construction: semester "rehearsal-p18" + REH- codes, so the seed
published version (2026-ODD/CSE) is never touched — publish supersedes per-term
only (unique_published_per_term). --allow-published only bypasses the global
guard; every write is REH-scoped. Dev needs no login (SCHED_REQUIRE_LOGIN
defaults off when DEBUG), so the anonymous Client idiom matches R5 exactly.
"""
from __future__ import annotations
import csv
import io
import os
import django  # noqa: E402
import pytest  # noqa: E402

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.core.management import call_command  # noqa: E402
from django.test import Client  # noqa: E402
from django.urls import reverse  # noqa: E402
from export.build import to_csv  # noqa: E402
from export.formats import build_ics  # noqa: E402
from scheduler.models import Room, Session  # noqa: E402
from scheduler.models_section import Section  # noqa: E402
from scheduler.models_version import TimetableVersion  # noqa: E402

SEM, DEPT = "rehearsal-p18", "REH"
DAY = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
W = "OFFICIAL:reh Mon 08:00-18:00|Tue 08:00-18:00|Wed 08:00-18:00|Thu 08:00-18:00|Fri 08:00-18:00"
LB = "OFFICIAL:rehlab Mon 11:00-14:00|Tue 11:00-14:00|Wed 11:00-14:00|Thu 11:00-14:00|Fri 11:00-14:00"
ROOMS_CSV = ("room_id,erp_id,capacity,type,home_dept,windows\n" + "\n".join([
    f"REH-R{i},,60,theory,REH,{W}" for i in range(1, 7)]) +
    f"\nREH-L1,,30,lab,REH,{LB}\nREH-L2,,30,lab,REH,{LB}\n")
SESSIONS_CSV = ("session_id,course,duration_min,teacher,section_ids,combined_strength,"
    "is_merged,required_room_type,windows_group\n" + "\n".join([
    "REH-S01,REH-C01,60,REH-T2,REH-A,25,false,,", "REH-S02,REH-C02,60,REH-T3,REH-B,30,false,,",
    "REH-S03,REH-C03,90,REH-T4,REH-A,35,false,,", "REH-S04,REH-C04,60,REH-T5,REH-B,28,false,,",
    "REH-S05,REH-C05,90,REH-T6,REH-A,40,false,,", "REH-S06,REH-C06,60,REH-T1,REH-B,22,false,,",
    "REH-S07,REH-C07,90,REH-T2,REH-A,32,false,,", "REH-S08,REH-C08,60,REH-T3,REH-B,45,false,,",
    "REH-S09,REH-C09,90,REH-T4,REH-A,26,false,,", "REH-S10,REH-C10,60,REH-T5,REH-B,38,false,,",
    "REH-S11,REH-C11,90,REH-T6,REH-A,30,false,,", "REH-S12,REH-C12,60,REH-T1,REH-B,24,false,,",
    "REH-S13,REH-C13,90,REH-T2,REH-A,42,false,,", "REH-S14,REH-C14,120,REH-T3,REH-B,24,false,lab,",
    "REH-S15,REH-C15,90,REH-T4,REH-A;REH-B,50,true,,"]) + "\n")


def _rows(version):
    return sorted((a.session_id, a.day, a.start, a.end, a.room_id)
                  for a in version.assignments.all())


def test_rehearsal_week(tmp_path):
    call_command("migrate", verbosity=0)
    call_command("seed_mock")
    seed = TimetableVersion.objects.get(semester="2026-ODD", department="CSE", state="published")
    seed_rows = _rows(seed)
    rooms_csv, sessions_csv = tmp_path / "rooms.csv", tmp_path / "sessions.csv"
    rooms_csv.write_text(ROOMS_CSV)
    sessions_csv.write_text(SESSIONS_CSV)
    call_command("import_rooms", str(rooms_csv), "--confirm", "--allow-published")
    call_command("import_sessions", str(sessions_csv), "--confirm", "--allow-published",
                 "--semester", SEM, "--department", DEPT)
    draft = TimetableVersion.objects.create(semester=SEM, department=DEPT, state="draft")
    try:
        assert Client().post(reverse("ui:publish", args=[draft.pk])).status_code == 204
        draft.refresh_from_db()
        assert draft.state == "published"
        stored = _rows(draft)
        assert len(stored) == len(seed_rows) + 15  # every rehearsal session placed, seed rows ride along
        assert {f"REH-S{n:02d}" for n in range(1, 16)} <= {s for s, _, _, _, _ in stored}
        shape = [{"session_id": s, "day": d, "start": st, "end": e, "room_id": r}
                 for s, d, st, e, r in stored]
        csv_rows = list(csv.DictReader(io.StringIO(to_csv(shape, version=f"{SEM}/{DEPT}"))))
        assert len(csv_rows) == len(stored)  # counts == placed
        assert {(r["session"], r["day"], r["start"], r["room"]) for r in csv_rows} == \
            {(s, DAY[d], st, r) for s, d, st, _, r in stored}
        ics = build_ics(shape, version=f"{SEM}/{DEPT}")
        assert ics.count("BEGIN:VEVENT") == len(stored) == ics.count("RRULE:FREQ=WEEKLY")
    finally:
        Room.objects.filter(code__startswith="REH-").delete()
        Session.objects.filter(code__startswith="REH-").delete()
        Section.objects.filter(code__startswith="REH-").delete()
        TimetableVersion.objects.filter(semester=SEM).delete()
    seed.refresh_from_db()
    assert seed.state == "published" and _rows(seed) == seed_rows  # seed published still intact
