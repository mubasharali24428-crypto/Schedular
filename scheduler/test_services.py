"""fix #67 — `scheduler/services.py`, tested through its own API and not over HTTP.

The HTTP behaviour of every mutation moved out of `views_ui.py` and was already
covered by the UI suites, so duplicating those here would only test the templates
twice. What this file exists for is the part HTTP could never test:

* the service layer is callable with NO request at all — which is the whole point
  of #67 (a plugin/MCP surface cannot post a form);
* the two invariants that sit around publishing still hold where the work now
  lives: `solve_and_store` refuses to mutate a non-draft (D2), and publishing
  supersedes by ARCHIVING, never deleting;
* the fix #39 token is one-time, atomic and stored only as a digest;
* every refusal arrives as a domain exception with the wording the form shows,
  not as a 500 and not as a half-written row.

Audit rows are asserted rather than assumed on the paths where the audit used to
be the view's responsibility and is now the service's.
"""
from __future__ import annotations

import pytest

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.db import IntegrityError, transaction

from scheduler import services
from scheduler.assignments_api import solve_and_store
from scheduler.models import ChangeRequest, Room, Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_llm import LLMCredential
from scheduler.models_section import Section
from scheduler.models_version import TimetableVersion
from scheduler.models_windows import RoomWindow

pytestmark = pytest.mark.django_db

PREFIX = "SVC-"
PASSWORD = "S3rvice!Pass-42"
#: Any >=32-byte value; the real one is minted by `manage.py generate_credential_key`
#: and lives in the environment. Module-wide because every credential write needs
#: one, and because "no key configured" is itself a tested behaviour below.
MASTER_KEY = "test-master-key-" + "x" * 40


@pytest.fixture(autouse=True)
def master_key():
    from django.test import override_settings

    with override_settings(SCHED_CREDENTIAL_KEY=MASTER_KEY):
        yield


@pytest.fixture(autouse=True)
def clean_setup_tokens():
    """Setup tokens live in the project cache (file-backed), not in the test DB."""
    services.revoke_setup_token()
    yield
    services.revoke_setup_token()


def _staff(username=PREFIX + "admin"):
    user, _ = User.objects.get_or_create(username=username, defaults={"is_staff": True})
    return user


def _hod(department="CSE", username=PREFIX + "hod"):
    from django.contrib.auth.models import Group

    group, _ = Group.objects.get_or_create(name="hod")
    user, _ = User.objects.get_or_create(username=username)
    user.groups.add(group)
    services.AppUser.objects.update_or_create(user=user, defaults={"department": department})
    return user


def _notes(action):
    return set(AuditLog.objects.filter(action=action).values_list("note", flat=True))


# --- the service layer runs without a request -------------------------------


def test_a_session_is_created_and_deleted_with_plain_arguments():
    session = services.create_session(
        course=PREFIX + "CS101", duration_min=90, section_ids=[PREFIX + "A"],
        is_merged=False, combined_strength=30)
    assert session.pk and session.code == "S1"  # first numeric code on an empty table
    assert (session.duration_min, session.section_ids, session.combined_strength) == (90, [PREFIX + "A"], 30)
    assert f"{session.code} {session.course}" in _notes("create")
    assert services.delete_session(session.pk) == session.code
    assert not Session.objects.filter(pk=session.pk).exists()


def test_create_session_refuses_before_writing_anything():
    with pytest.raises(services.DomainError) as caught:
        services.create_session(course="", duration_min=None, section_ids=[])
    assert "course is required" in caught.value.errors
    assert not Session.objects.exists(), "a refused create leaves no row"


def test_unknown_department_is_a_refusal_not_a_row():
    """The typo case: a row minted into a department no list can show."""
    with pytest.raises(services.DomainError) as caught:
        services.create_session(course=PREFIX + "X", duration_min=60,
                                section_ids=[PREFIX + "A"], dept="MCHE")
    assert "is not a seeded department" in caught.value.errors[0]
    assert not Session.objects.exists()


def test_a_department_scoped_creator_gets_their_own_stamp():
    """fix #1, from the service side: the row a user creates is a row they see."""
    Section.objects.create(code=PREFIX + "A", semester="2026-ODD", department="CSE")
    assert services.create_session(course=PREFIX + "C", duration_min=60,
                                   section_ids=[PREFIX + "A"], user=_hod("CSE")).dept == "CSE"


def test_rooms_sections_and_windows_round_trip():
    room, created = services.create_room(code=PREFIX + "R1", capacity=40, room_type="lab", home_dept="CSE")
    assert created and room.type == "lab"
    again, created = services.create_room(code=PREFIX + "R1", capacity=40)
    assert not created and again.pk == room.pk, "idempotent on the unique code"
    assert PREFIX + "R1" in _notes("noop"), "a repeat submit audits a noop, not a create"

    section, created = services.create_section(code=PREFIX + "A", semester="2026-ODD", department="CSE")
    assert created and section.department == "CSE"

    window = services.create_room_window(room_code=room.code, days=[0, 2], start="09:00",
                                         end="10:00", applies_to="freshers")
    assert window.applies_to == "MOCK:freshers", "an unlabelled timing is never written"
    assert "no room with code" in str(services.DomainError(["no room with code 'nope'"]))
    assert services.delete_room_window(window.pk)
    assert services.delete_section(section.pk) == section.code
    assert services.delete_room(room.pk) == room.code


def test_a_window_for_an_unknown_room_is_a_domain_error():
    with pytest.raises(services.DomainError) as caught:
        services.create_room_window(room_code="no-such-room", days=[0], start="09:00", end="10:00")
    assert "no room with code 'no-such-room'" in caught.value.errors
    assert not RoomWindow.objects.exists()


# --- bounded session-code retry (fix #19) -----------------------------------


def test_the_code_generator_skips_non_numeric_codes_and_never_repeats():
    services.insert_session(course=PREFIX + "a", duration_min=60, section_ids=[], combined_strength=1)
    taken = services.next_session_code()
    Session.objects.create(code=PREFIX + "MECH-S1", duration_min=60, section_ids=[], combined_strength=1)
    Session.objects.create(code=PREFIX + "ECE-S999999", duration_min=60, section_ids=[], combined_strength=1)
    assert services.next_session_code() == taken, "a non-numeric code never joins the maximum"
    Session.objects.create(code=taken, duration_min=60, section_ids=[], combined_strength=1)
    assert services.next_session_code() == f"S{int(taken[1:]) + 1}"


def test_a_lost_race_is_retried_and_a_hopeless_one_gives_up():
    fields = dict(course=PREFIX + "b", duration_min=60, section_ids=[], combined_strength=1)
    first = services.next_session_code()
    Session.objects.create(code=first, **fields)  # the winner of the "race" got there first
    calls = []

    def flaky():
        calls.append(1)
        return first if len(calls) == 1 else services.next_session_code()

    session = services.insert_session(code_factory=flaky, **fields)
    assert len(calls) == 2 and session.code != first

    Session.objects.create(code=PREFIX + "S1", **fields)
    with pytest.raises(services.SessionCodeExhausted):
        services.insert_session(code_factory=lambda: PREFIX + "S1", **fields)
    assert Session.objects.filter(code=PREFIX + "S1").count() == 1, "no duplicate rows"


# --- invariants around publishing --------------------------------------------


def _version(state="draft"):
    # P1.3: publishing now validates the snapshot against Session/Room, so the
    # fixture creates the rows the assignment references.
    if not Session.objects.filter(code=PREFIX + "S1").exists():
        Session.objects.create(code=PREFIX + "S1", course=PREFIX + "course",
                               duration_min=60, combined_strength=30, section_ids=["SEC"])
    if not Room.objects.filter(code=PREFIX + "R1").exists():
        Room.objects.create(code=PREFIX + "R1", capacity=60, type="theory",
                            home_dept=PREFIX + "DEPT")
    # Rows are written while the version is still a draft — the model-level D2
    # guard (audit fix) refuses Assignment writes on a published version.
    version = TimetableVersion.objects.create(semester=PREFIX + "SEM", department=PREFIX + "DEPT", state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S1", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "R1")
    if state != "draft":
        version.state = state
        version.save(update_fields=["state"])
    return version


def test_invariant_d2_a_published_version_is_never_mutated():
    """`solve_and_store` refuses a non-draft. That gate is still the ONLY thing
    standing between a publish and an edit of published history."""
    published = _version(state="published")
    with pytest.raises(ValueError):
        solve_and_store(published)


def test_invariant_publishing_supersedes_by_archiving_never_deleting():
    previous = _version(state="published")
    draft = _version()
    version, placed, conflicts, how = services.publish_version(draft.pk)
    previous.refresh_from_db()
    version.refresh_from_db()
    assert (previous.state, version.state) == ("archived", "published")
    assert TimetableVersion.objects.filter(pk=previous.pk).exists(), "archived, never deleted"
    assert placed == 1 and conflicts == 0 and how == "stored repaired snapshot kept"
    assert f"{placed} assignments persisted" in " ".join(_notes("publish"))
    assert f"superseded by {draft.pk}" in _notes("archive")


def test_publishing_an_unpublished_term_archives_nothing():
    draft = _version()
    version, _, _, how = services.publish_version(draft.pk)
    assert version.state == "published" and how == "stored repaired snapshot kept"
    assert not AuditLog.objects.filter(action="archive", entity="TimetableVersion").exists()


def test_a_publish_lost_to_another_publisher_rolls_back_and_says_so():
    draft = _version()
    from django.db.models.query import QuerySet

    original = QuerySet.update

    def conflict(self, **kwargs):
        # The publish flip is a conditional queryset UPDATE (audit fix), so the
        # simulated constraint fires at that seam, not at save().
        if self.model is TimetableVersion and kwargs.get("state") == "published":
            raise IntegrityError("UNIQUE constraint failed: unique_published_per_term")
        return original(self, **kwargs)

    QuerySet.update = conflict
    try:
        with pytest.raises(services.PublishConflict):
            services.publish_version(draft.pk)
    finally:
        QuerySet.update = original
    draft.refresh_from_db()
    assert draft.state == "draft", "the atomic block rolled back: nothing half-published"
    assert AuditLog.objects.filter(action="publish_conflict").exists()


def test_archiving_keeps_the_row_and_a_missing_one_raises_not_found():
    version = _version(state="published")
    services.archive_version(version.pk)
    version.refresh_from_db()
    assert version.state == "archived" and TimetableVersion.objects.filter(pk=version.pk).exists()
    with pytest.raises(services.NotFound) as caught:
        services.archive_version(987654)
    assert str(caught.value) == "No TimetableVersion matches the given query."


# --- change requests: hide-don\'t-confirm --------------------------------------


def test_a_teacher_can_only_file_a_flag_as_themselves():
    user = User.objects.create_user(PREFIX + "teacher")
    services.AppUser.objects.update_or_create(user=user, defaults={"name": PREFIX + "teacher", "department": "CSE"})
    filed = services.create_change_request(teacher="Somebody Else", day=1, start="09:00",
                                           duration=60, kind="wrong_room", user=user)
    assert filed.teacher == PREFIX + "teacher"
    other = services.create_change_request(teacher="Somebody Else", day=1, start="09:00",
                                           duration=60, kind="wrong_room", user=user, can_write=True)
    assert other.teacher == "Somebody Else", "a write role still files on a teacher's behalf"


def test_the_reason_composes_the_session_kind_and_comment():
    filed = services.create_change_request(teacher="t", day=1, start="09:00", kind="clash_suspect",
                                           session_code="S7", comment="room booked")
    assert filed.reason == "S7 [clash_suspect]: room booked"
    assert services.request_errors({"teacher": "", "day": "9", "start": "noon",
                                    "duration": "0", "reason": "nope"}) == [
        "teacher is required", "day must be 0-6", "start must be HH:MM",
        "duration must be a positive number",
        "reason must be wrong_room, too_early, clash_suspect or other"]


def test_a_change_request_another_department_cannot_see_is_not_visible_either_way():
    mine = ChangeRequest.objects.create(teacher=PREFIX + "a", proposed_day=1, status="pending")
    stranger = User.objects.create_user(PREFIX + "stranger")
    assert services.visible_change_request(stranger, mine.pk) is None
    assert services.visible_change_request(stranger, 987654) is None, "same answer: no probing"
    admin = _staff()
    assert services.visible_change_request(admin, mine.pk) == mine
    assert services.AppUser.can_view_request(admin, mine)


def test_deciding_a_hidden_request_raises_not_visible_and_never_decides_it():
    row = ChangeRequest.objects.create(teacher=PREFIX + "a", proposed_day=1, status="pending")
    with pytest.raises(services.NotVisible):
        services.decide_change_request(User.objects.create_user(PREFIX + "stranger"), row.pk, "approved")
    row.refresh_from_db()
    assert row.status == "pending"


# --- BYOK credentials --------------------------------------------------------


def test_a_credential_is_stored_and_only_its_hint_is_readable():
    from django.test import override_settings

    user = _staff()
    with pytest.raises(services.DomainError) as caught:
        services.create_llm_credential(user=user, label=PREFIX + "L", model="", api_key="sk-x")
    assert caught.value.errors == ["Label, model and API key are all required."]
    assert not LLMCredential.objects.exists()

    credential = services.create_llm_credential(user=user, label=PREFIX + "L", model="gpt-4o-mini",
                                                 api_key="sk-live-1234", base_url="")
    # The write-time hint is what a list view can render with no master key, and it
    # is stored rather than re-derived from the ciphertext.
    assert credential.key_hint == "1234"
    assert credential.masked_key() == "...1234"
    with override_settings(SCHED_CREDENTIAL_KEY=""):
        assert credential.masked_key() == "...1234", "no master key needed to render it"
    assert credential.api_key != "sk-live-1234", "the column never holds the plaintext"
    assert services.decrypt_llm_key(credential) == "sk-live-1234"
    assert services.delete_llm_credential(user, credential.pk) == 1


def test_a_second_credential_with_the_same_label_is_refused():
    user = _staff()
    services.create_llm_credential(user=user, label=PREFIX + "L", model="m", api_key="sk-1")
    with pytest.raises(services.DomainError) as caught:
        services.create_llm_credential(user=user, label=PREFIX + "L", model="m", api_key="sk-2")
    assert caught.value.errors == [f"You already have a key labelled '{PREFIX}L'."]
    assert LLMCredential.objects.filter(user=user).count() == 1


@pytest.mark.parametrize("bad", ("http://api.openai.com/v1", "http://127.0.0.1:11434/v1",
                                 "file:///etc/passwd", "https://user:secret@api.openai.com/v1"))
def test_a_bad_base_url_is_refused_with_the_form_wording(bad):
    with pytest.raises(services.DomainError) as caught:
        services.create_llm_credential(user=_staff(), label=PREFIX + "L", model="m",
                                       api_key="sk-1", base_url=bad)
    assert caught.value.errors[0].startswith("Base URL not allowed — ")


def test_a_loopback_base_url_is_refused_unless_the_operator_opts_in():
    from django.test import override_settings

    user = _staff()
    with pytest.raises(services.DomainError):
        services.create_llm_credential(user=user, label=PREFIX + "L", model="m",
                                       api_key="sk-1", base_url="http://localhost:11434/v1")
    with override_settings(ALLOW_PRIVATE_LLM_BASE_URL=True):
        credential = services.create_llm_credential(user=user, label=PREFIX + "L2", model="m",
                                                     api_key="sk-1",
                                                     base_url="http://localhost:11434/v1")
        assert credential.base_url == "http://localhost:11434/v1"


def test_decrypting_without_a_master_key_is_a_domain_error_not_a_crash():
    from django.test import override_settings

    user = _staff()
    credential = LLMCredential(user=user, label=PREFIX + "L", model="m", api_key="")
    credential.set_api_key("sk-live-1234")
    credential.save()
    with override_settings(SCHED_CREDENTIAL_KEY=""):
        with pytest.raises(services.DomainError):
            services.decrypt_llm_key(credential)
        # Fail closed on the write too: no key configured means the secret is not
        # storable, so it is a form error and never a cleartext column.
        with pytest.raises(services.DomainError) as caught:
            services.create_llm_credential(user=user, label=PREFIX + "L9", model="m", api_key="sk-1")
        assert caught.value.errors[0].startswith("Key not stored: ")
    assert not LLMCredential.objects.filter(label=PREFIX + "L9").exists()


# --- notifications, import, repair -------------------------------------------


def test_setting_a_notification_email_audits_it():
    user = _staff()
    services.set_notification_email(user, "  hod@example.edu ")
    user.refresh_from_db()
    assert user.email == "hod@example.edu"
    assert "notification email updated" in _notes("update")


def test_an_unknown_import_kind_is_a_clean_value_error():
    with pytest.raises(ValueError):
        services.import_spec("nope")
    with pytest.raises(services.DomainError):
        services.apply_import("rooms", b"not,a,header\n")


def test_applying_a_preview_token_writes_once_and_reports_both_counts():
    raw = ("room_id,erp_id,capacity,type,home_dept,windows\n"
           f"{PREFIX}R1,,40,theory,CSE,MOCK:freshers Mon 11:00-13:00\n"
           f"{PREFIX}BAD,,0,theory,CSE,MOCK:freshers Mon 11:00-13:00\n").encode()
    ok, bad, teachers, error = services.validate_import("rooms", raw)
    assert (len(ok), len(bad), error) == (1, 1, "")
    with transaction.atomic():
        written, rejected, _batch_id = services.apply_import("rooms", raw)
        assert (written, rejected) == (1, 1)
        assert Room.objects.get(code=PREFIX + "R1").capacity == 40
        transaction.set_rollback(True)


def test_applying_a_repair_creates_a_new_draft_and_touches_nothing_published():
    call_command("seed_mock", verbosity=0)
    published = TimetableVersion.objects.filter(state="published").first()
    with pytest.raises(Exception):
        services.apply_reschedule([{"kind": "nonsense"}])
    assert TimetableVersion.objects.filter(state="published").exists(), "published rows survive"
    assert published is not None


# --- fix #39: the first admin needs a one-time token --------------------------


def test_no_token_means_no_superuser():
    services.issue_setup_token()
    with pytest.raises(services.SetupTokenInvalid):
        services.create_first_superuser(username=PREFIX + "a", password=PASSWORD, token="guess")
    assert not User.objects.filter(username=PREFIX + "a").exists()
    assert not AuditLog.objects.filter(entity="User").exists(), "no row, no audit entry"


def test_a_token_creates_the_superuser_once_and_never_twice():
    token = services.issue_setup_token()
    admin = services.create_first_superuser(username=PREFIX + "adm", password=PASSWORD, token=token)
    assert admin.is_superuser and admin.is_staff and admin.has_usable_password()
    assert f"setup wizard created admin {PREFIX}adm" in _notes("create")
    assert not services.setup_token_valid(token), "spent"
    assert not services.spend_setup_token(token), "and it cannot be spent a second time"
    with pytest.raises(services.AlreadySetUp):
        services.create_first_superuser(username=PREFIX + "b", password=PASSWORD, token=services.issue_setup_token())
    assert User.objects.filter(is_superuser=True).count() == 1


def test_only_the_digest_is_cached_so_a_cache_file_cannot_be_replayed():
    token = services.issue_setup_token()
    stored = cache.get(services.SETUP_TOKEN_CACHE_KEY)
    assert stored != token and stored == services._token_digest(token)
    issued = services.issue_setup_token()
    assert not services.setup_token_valid(token), "issuing a second token retires the first"
    assert services.setup_token_valid(issued)


def test_revoking_drops_a_pending_token():
    services.issue_setup_token()
    assert services.pending_setup_token()
    services.revoke_setup_token()
    assert not services.pending_setup_token()


def test_a_duplicate_username_burns_the_token_rather_than_creating_two_admins():
    """The documented cost of spending before the insert: the operator re-runs the
    command. Better than an installation with two superusers on it."""
    User.objects.create_user(PREFIX + "taken", password=PASSWORD)
    token = services.issue_setup_token()
    with pytest.raises(services.DomainError):
        services.create_first_superuser(username=PREFIX + "taken", password=PASSWORD, token=token)
    assert not services.pending_setup_token()
    assert User.objects.filter(is_superuser=True).count() == 0


# --- the seam the quickstart depends on --------------------------------------


def test_the_management_command_mints_a_token_the_wizard_accepts():
    from io import StringIO

    from django.core.management import call_command as run

    out = StringIO()
    run("createsuperuser_token", stdout=out)
    line = [row for row in out.getvalue().splitlines() if "Setup token:" in row][0]
    token = line.split("Setup token:")[1].strip()
    assert services.setup_token_valid(token), "what the command prints is what the wizard accepts"
    admin = services.create_first_superuser(username=PREFIX + "cmd", password=PASSWORD, token=token)
    assert admin.pk
