"""Real-week rehearsal against the current DB, including the ERP read path.

    python manage.py rehearse_week
    python manage.py rehearse_week --department CSE --semester rehearsal-2026-10-25

What it does, in order:
1. Refuses a non-`rehearsal-` semester, so a real published snapshot is never
   the target by accident.
2. Refuses to publish while active webhook endpoints exist unless
   `--allow-webhooks` is passed (a rehearsal must not page the ERP by default).
3. Reuses the newest draft for the term (or creates one), solves only that
   department against the whole room inventory, validates, and publishes.
   Teacher notifications are suppressed unless `--notify` is passed.
4. Reads the published snapshot back through the **real `/api/v2` HTTP surface**
   with an ephemeral read token, then revokes the token.
5. Builds the CSV and ICS exports from the saved snapshot and reports room use.
6. Optionally writes `report.json`, `week.csv` and `week.ics` to `--out`.

The current published semester is untouched because the target semester is a
separate `rehearsal-*` term; a rerun supersedes the previous rehearsal snapshot
by archiving it, never deleting it.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.test import Client
from django.test.utils import override_settings
from django.utils import timezone

from export.build import to_csv
from export.formats import build_ics
from scheduler import faculty_seed, services
from scheduler.models import Room, Session
from scheduler.models_notify import WebhookEndpoint
from scheduler.models_token import ApiToken
from scheduler.models_version import TimetableVersion

PAGE_SIZE = 500


def _api_host() -> str:
    allowed = [host for host in getattr(settings, "ALLOWED_HOSTS", []) if host and host != "*"]
    if allowed:
        return allowed[0].lstrip(".")
    return "localhost"


class Command(BaseCommand):
    help = "Rehearse a real week into a rehearsal-* term and verify the ERP read path."

    def add_arguments(self, parser):
        parser.add_argument("--department", default=faculty_seed.DEPARTMENT,
                            help=f"department to solve (default {faculty_seed.DEPARTMENT})")
        parser.add_argument("--semester", default=None,
                            help="rehearsal-* term (default rehearsal-<today>)")
        parser.add_argument("--out", default="", help="directory for report.json/week.csv/week.ics")
        parser.add_argument("--seed-faculty-rooms", action="store_true",
                            help="load the owner-supplied 7 rooms + 5 labs first")
        parser.add_argument("--allow-webhooks", action="store_true",
                            help="allow this rehearsal publish to reach active webhook endpoints")
        parser.add_argument("--notify", action="store_true",
                            help="send teacher publish notifications (off by default)")
        parser.add_argument("--keep-published", action="store_true",
                            help="leave the rehearsal snapshot published (default: archive "
                                 "it after verification so it does not become the live dashboard)")

    def handle(self, *args, **options):
        started = time.perf_counter()
        department = (options["department"] or "").strip()
        semester = (options["semester"] or "").strip() or (
            f"rehearsal-{timezone.localdate():%Y-%m-%d}")
        if not semester.startswith("rehearsal-"):
            raise CommandError(
                f"refusing semester {semester!r}: a rehearsal must target a "
                "'rehearsal-*' term, never a real published semester")
        if not department:
            raise CommandError("--department must be non-empty")
        if not Session.objects.filter(dept=department).exists():
            raise CommandError(f"no sessions stored for department {department!r}")
        if not Room.objects.exists():
            raise CommandError("no rooms exist — import or seed rooms first")
        if (WebhookEndpoint.objects.filter(active=True).exists()
                or (getattr(settings, "SCHED_WEBHOOK_URL", "") or "").strip()):
            if not options["allow_webhooks"]:
                raise CommandError(
                    "active webhook endpoints would receive this rehearsal publish; "
                    "pass --allow-webhooks or deactivate them")

        if options["seed_faculty_rooms"]:
            call_command("seed_faculty_rooms", dept=department, verbosity=0)

        draft = (TimetableVersion.objects
                 .filter(semester=semester, department=department, state="draft")
                 .order_by("-id").first())
        if draft is None:
            draft = TimetableVersion.objects.create(
                semester=semester, department=department, state="draft")
        self.stdout.write(f"draft {draft.pk}: {semester}/{department}")

        from scheduler.assignments_api import solve_and_store

        try:
            _placed, conflicts = solve_and_store(draft, department=department)
        except Exception as exc:  # noqa: BLE001 — leave the draft for inspection
            raise CommandError(
                f"solve failed ({exc}); draft {draft.pk} kept for inspection") from exc
        draft.refresh_from_db()
        validation = services.validate_draft(draft)
        if validation["hard"]:
            raise CommandError(
                f"draft {draft.pk} failed validation; not published:\n- "
                + "\n- ".join(validation["hard"]))

        with override_settings(NOTIFY_ON_PUBLISH=bool(options["notify"])):
            published, _stored, publish_conflicts, how = services.publish_version(draft.pk)
        published.refresh_from_db()
        rows = list(published.assignments.order_by("session_id", "day", "start"))
        shape = [{"session_id": row.session_id, "day": row.day, "start": row.start,
                  "end": row.end, "room_id": row.room_id} for row in rows]

        api = self._check_erp_api(semester, department, rows)
        label = f"{semester}/{department}"
        csv_text = to_csv(shape, version=label)
        ics_text = build_ics(shape, version=label)

        checked_state = published.state
        cleanup = ""
        if not options["keep_published"]:
            published = services.archive_version(published.pk)
            cleanup = ("archived after verification; the live dashboard is untouched "
                       "(pass --keep-published to leave it live)")
            self.stdout.write(cleanup)

        faculty_codes = {room["code"] for room in faculty_seed.ROOMS}
        labs = {room["code"] for room in faculty_seed.ROOMS if room["type"] == "lab"}
        rooms_used = sorted({row.room_id for row in rows})
        report = {
            "generated_at": timezone.now().isoformat(),
            "semester": semester,
            "department": department,
            "version": published.pk,
            "checked_state": checked_state,
            "state": published.state,
            "cleanup": cleanup,
            "placed": len(rows),
            "solve_conflicts": conflicts,
            "publish_conflicts": publish_conflicts,
            "how": how,
            "validation_warnings": validation["warnings"],
            "rooms_used": rooms_used,
            "faculty_rooms_available": len(faculty_codes & set(
                Room.objects.filter(code__in=faculty_codes).values_list("code", flat=True))),
            "faculty_rooms_used": sorted(set(rooms_used) & faculty_codes),
            "labs_used": sorted(set(rooms_used) & labs),
            "api": api,
            "exports": {
                "csv_rows": len(shape),
                "csv_bytes": len(csv_text.encode("utf-8")),
                "ics_events": ics_text.count("BEGIN:VEVENT"),
            },
            "notifications": bool(options["notify"]),
            "elapsed_s": round(time.perf_counter() - started, 2),
        }

        self.stdout.write(self.style.SUCCESS(
            f"published {published.pk}: {len(rows)} assignments, "
            f"{publish_conflicts} conflicts ({how})"))
        self.stdout.write(
            f"validation: {len(validation['warnings'])} warning(s), 0 hard")
        self.stdout.write(
            f"ERP API: {api['assignments']} assignment(s), versions listed={api['version_listed']}, "
            f"snapshot match={api['match']}")
        self.stdout.write(
            f"faculty inventory: {report['faculty_rooms_available']} room(s); "
            f"used {len(report['faculty_rooms_used'])} "
            f"({', '.join(report['faculty_rooms_used']) or 'none'}); "
            f"labs used {', '.join(report['labs_used']) or 'none'}")
        self.stdout.write(
            f"exports: CSV {report['exports']['csv_bytes']} bytes, "
            f"ICS {report['exports']['ics_events']} event(s)")

        out = (options["out"] or "").strip()
        if out:
            target = Path(out)
            target.mkdir(parents=True, exist_ok=True)
            (target / "report.json").write_text(
                json.dumps(report, indent=2, default=str), encoding="utf-8")
            (target / "week.csv").write_text(csv_text, encoding="utf-8")
            (target / "week.ics").write_text(ics_text, encoding="utf-8")
            self.stdout.write(f"artifacts: {target}")
        services.audit(
            "rehearse_week", "TimetableVersion", published.pk,
            f"{label}: {len(rows)} rows, api match={api['match']}")
        self.stdout.write(f"elapsed: {report['elapsed_s']}s")

    def _check_erp_api(self, semester, department, rows):
        """Read the snapshot back over HTTP with a temporary read token."""
        token, plaintext = ApiToken.generate(
            label=f"rehearsal-{semester}-{department}"[:64], scopes=["read"])
        client = Client(SERVER_NAME=_api_host())
        headers = {"HTTP_AUTHORIZATION": f"Bearer {plaintext}"}
        base = f"/api/v2/versions/{semester}/{department}/assignments"
        expected = {(row.session_id, row.day, row.start, row.end, row.room_id)
                    for row in rows}
        try:
            listed = client.get("/api/v2/versions", {"page_size": PAGE_SIZE}, **headers)
            if listed.status_code != 200:
                raise CommandError(
                    f"ERP API list failed: HTTP {listed.status_code} "
                    f"{listed.content[:200]!r}")
            version_listed = any(
                item["semester"] == semester and item["department"] == department
                for item in listed.json().get("items", []))

            items, page = [], 1
            while True:
                response = client.get(base, {"page": page, "page_size": PAGE_SIZE}, **headers)
                if response.status_code != 200:
                    raise CommandError(
                        f"ERP API assignments failed: HTTP {response.status_code} "
                        f"{response.content[:200]!r}")
                body = response.json()
                items.extend(body.get("items", []))
                if not body.get("items") or len(items) >= body.get("count", 0):
                    break
                page += 1
        finally:
            token.revoke()

        actual = {(item["session"], item["day"], item["start"], item["end"], item["room"])
                  for item in items}
        if actual != expected:
            raise CommandError(
                f"ERP API returned {len(actual)} rows but the snapshot has {len(expected)}; "
                "the read path and the snapshot disagree")
        return {
            "version_listed": version_listed,
            "assignments": len(items),
            "match": True,
        }
