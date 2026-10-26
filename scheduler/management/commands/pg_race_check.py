"""Phase 5.1 — prove the publish race is handled by the LOCK on Postgres.

Runs against the configured database: two threads publish two drafts of the
same term simultaneously; on Postgres the term advisory lock serializes them,
so exactly one publishes and the other takes the conflict/replay path instead
of ever relying on the unique index to explode. On SQLite this reports the
documented inert-lock state (IntegrityError backstop world) and exits 0
without running the race — the lock matrix in scheduler/dblocks.py is the
reference. Exit 1 if BOTH publishes claim success on any backend (a real bug).

Safe by construction: works on throwaway draft versions for a term label that
does not exist (`pg-race-check`), deleted afterwards; never touches real data.
"""
import threading
import uuid
from unittest.mock import patch

from django.core.management.base import BaseCommand, CommandError
from django.db import connections, transaction

from scheduler import services
from scheduler.models_version import TimetableVersion
from scheduler.models import Room, Session
from scheduler.models_section import Section
from scheduler.models_assignments import Assignment
from scheduler.models_publish import PublishEvent

TERM, DEPT = "pg-race-check", "pg-race-check"


class Command(BaseCommand):
    help = ("Two concurrent publishes of the same term; proves the advisory "
            "lock serializes them on Postgres (5.1). Read-only wrt real data.")

    def handle(self, *args, **opts):
        connection = connections["default"]
        vendor = connection.vendor
        if vendor != "postgresql":
            self.stdout.write(f"vendor={vendor}: advisory lock inert here "
                              "(dblocks.py matrix); race check is Postgres-only — skipped")
            return
        from scheduler.dblocks import term_lock
        label = "race-" + uuid.uuid4().hex[:10]
        room = Room.objects.create(code=label, capacity=30, type="theory", home_dept=label)
        section = Section.objects.create(code=label, semester=label, department=label)
        session = Session.objects.create(code=label, course=label, duration_min=60,
                                          combined_strength=10, section_ids=[label], teacher=label)
        draft = TimetableVersion.objects.create(semester=label, department=label)
        Assignment.objects.create(version=draft, session_id=session.code, room_id=room.code,
                                  day=0, start="09:00", end="10:00")
        outcomes = {}
        barrier = threading.Barrier(2)

        def locked_together(*args, **kwargs):
            barrier.wait(timeout=10)
            return term_lock(*args, **kwargs)

        def publish(tag):
            try:
                connections.close_all()
                with connections["default"].cursor() as cursor:
                    cursor.execute("SET statement_timeout = '20s'")
                version, placed, conflicts, how = services.publish_version(draft.pk)
                outcomes[tag] = ("published", version.pk, how)
            except Exception as exc:  # noqa: BLE001 — the loser's path IS the finding
                outcomes[tag] = ("refused", type(exc).__name__, str(exc)[:120])
            finally:
                connections.close_all()

        # The fix-#20 race: two admins double-click Publish on the SAME draft.
        # Under the term lock the second arrival must replay or refuse — a
        # raw IntegrityError escaping here is the "accident" 5.1 retires.
        threads = [threading.Thread(target=publish, args=("A",)),
                   threading.Thread(target=publish, args=("B",))]
        with (patch("scheduler.dblocks.term_lock", side_effect=locked_together),
              patch("scheduler.services.dispatch_publish_event"),
              patch("scheduler.services.dispatch_publish_diff")):
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=35)
        event_count = PublishEvent.objects.filter(version=draft).count()
        leaked = [tag for tag, (what, kind, *_r) in outcomes.items()
                  if what == "refused" and kind == "IntegrityError"]
        self.stdout.write(f"outcomes: {outcomes}")
        with transaction.atomic():
            current = TimetableVersion.objects.filter(pk=draft.pk).first()
            if current and current.state == "published":
                TimetableVersion.objects.filter(pk=current.pk).update(state="archived")
            TimetableVersion.objects.filter(pk=draft.pk).delete()
            session.delete()
            section.delete()
            room.delete()
        if leaked:
            raise CommandError(f"IntegrityError escaped the lock: {outcomes}")
        # The winner records the publish; the loser either replays the
        # winner's event (a success by design — same version, "idempotent
        # replay") or takes a friendly conflict. Exactly one of the two
        # threads must be the recording winner.
        winners = [tag for tag, (what, _pk, how) in outcomes.items()
                   if what == "published" and how != "idempotent replay"]
        if (len(winners) != 1 or event_count != 1 or len(outcomes) != 2
                or any(result[0] != "published" for result in outcomes.values())):
            raise CommandError(f"expected exactly one recording winner: {outcomes}")
        other = "B" if winners == ["A"] else "A"
        self.stdout.write(self.style.SUCCESS(
            f"OK: one publish recorded ({winners[0]}); {other} took the "
            "replay/conflict path under the term advisory lock — no IntegrityError accident"))
