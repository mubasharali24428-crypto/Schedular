"""Wave 0 fixes #19/#20/#33/#34 — view-layer hardening in scheduler/views_ui.py.

Four changes that all live in the views layer, none of which had a test:
  #19 `S{count+1}` collided under concurrency and reused codes after a delete;
  #20 two publishes raced the unique_published_per_term constraint into a 500;
  #33 `base_url` was stored unvalidated, a landmine for every future caller;
  #34 /llm-keys/ was gated on `is_authenticated` only, so any teacher could
      create a credential and trigger outbound provider calls.

Every test that writes wraps itself in transaction.atomic() + set_rollback(True):
a write must not be visible to the assertion that runs after it, not merely
undone at teardown. pytest-django's `django_db` owns the schema and rolls each
test back, so nothing reaches the shared dev db.sqlite3.
"""
from __future__ import annotations

import socket

import pytest

from django.contrib.auth.models import Group, User
from django.core.management import call_command
from django.db import IntegrityError, connection, transaction
from django.test import Client, override_settings
from django.urls import reverse

from ai import providers
from scheduler import crypto, views_ui
from scheduler.assignments_api import solve_and_store
from scheduler.models import Session
from scheduler.models_assignments import Assignment
from scheduler.models_audit import AuditLog
from scheduler.models_llm import LLMCredential
from scheduler.models_version import TimetableVersion

PREFIX = "W0V-"
#: Any >=32-byte value; the real one is minted by `manage.py
#: generate_credential_key` and lives in the environment. The BYOK console writes
#: through `LLMCredential.set_api_key()`, which encrypts and refuses to store a
#: secret it cannot protect - so without a key every accepted-POST case below
#: would fail with `crypto.PlaintextRejected` before reaching its own assertion.
#: That refusal is the fix #43 behaviour and is deliberately NOT relaxed here:
#: these tests exercise the real encrypted path instead.
CREDENTIAL_KEY = "test-master-key-" + "x" * 40


pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def credential_key():
    """A master key for the whole module. Autouse rather than per-test so a case
    added later cannot silently start writing plaintext through a form."""
    with override_settings(SCHED_CREDENTIAL_KEY=CREDENTIAL_KEY):
        yield


@pytest.fixture
def migrated():
    """A data seeder, not a migration, so it stays.

    `_next_session_code()` derives its max over the seeded `S<int>` codes, and the
    seed's non-numeric `MECH-S1` / `ECE-S*` rows are exactly what the skip branch
    exists for — without them the derivation tests measure nothing.
    """
    call_command("seed_mock")


@pytest.fixture
def actors(migrated):
    """Three roles as scheduler.security.role_of() resolves them: staff -> admin,
    group 'hod' -> hod, everyone else -> teacher."""
    hod_group, _ = Group.objects.get_or_create(name="hod")
    admin = User.objects.create_user(PREFIX + "admin", is_staff=True)
    hod = User.objects.create_user(PREFIX + "hod")
    hod.groups.add(hod_group)
    return {"admin": admin, "hod": hod, "teacher": User.objects.create_user(PREFIX + "teacher")}


@pytest.fixture
def public_dns(monkeypatch):
    """netguard resolves the host before allowing it; answer every lookup with a
    public address so the accept-path test never touches the network."""
    def fake(host, port, *args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "",
                 ("93.184.216.34", port))]
    monkeypatch.setattr(socket, "getaddrinfo", fake)


def _client(user):
    client = Client()
    client.force_login(user)
    return client


def _fields(**extra):
    base = {"course": PREFIX + "Course", "duration_min": 60,
            "section_ids": [PREFIX + "SEC"], "combined_strength": 10}
    base.update(extra)
    return base


# --- #19: race-safe Session.code ---------------------------------------------


def test_derived_code_ignores_non_numeric_codes(migrated):
    """The seed carries `MECH-S1` and `ECE-S1`.., so the maximum is taken over the
    codes that actually match `S<int>` and nothing else — a non-numeric code is
    skipped, never parsed and never rejected."""
    with transaction.atomic():
        Session.objects.create(code=PREFIX + "MECH-S1", **_fields())
        Session.objects.create(code=PREFIX + "ECE-S999999", **_fields())
        numeric = [c for c in Session.objects.values_list("code", flat=True)
                   if c.startswith("S") and c[1:].isdigit()]
        assert numeric, "no S<int> code to derive from"
        assert views_ui._next_session_code() == f"S{max(int(c[1:]) for c in numeric) + 1}"
        transaction.set_rollback(True)


def test_derived_code_is_never_a_live_code(migrated):
    """The old `count()+1` handed out a code that already existed after a delete."""
    with transaction.atomic():
        taken = views_ui._next_session_code()
        Session.objects.create(code=taken, **_fields())
        following = views_ui._next_session_code()
        assert following != taken
        assert int(following[1:]) == int(taken[1:]) + 1
        transaction.set_rollback(True)


def test_create_retries_after_a_lost_race(migrated, monkeypatch):
    """Two creates that pick the same candidate: the constraint arbitrates and the
    loser re-derives and succeeds, rather than surfacing an IntegrityError."""
    with transaction.atomic():
        taken = views_ui._next_session_code()
        Session.objects.create(code=taken, **_fields())
        real, calls = views_ui._next_session_code, []

        def flaky():
            calls.append(1)
            return taken if len(calls) == 1 else real()

        monkeypatch.setattr(views_ui, "_next_session_code", flaky)
        session = views_ui._create_session(**_fields())
        assert len(calls) == 2, "the first insert lost the race and had to be retried"
        assert session.code != taken and session.pk is not None
        transaction.set_rollback(True)


def test_create_gives_up_cleanly_instead_of_raising_integrityerror(migrated, monkeypatch):
    monkeypatch.setattr(views_ui, "_next_session_code", lambda: PREFIX + "S1")
    with transaction.atomic():
        Session.objects.create(code=PREFIX + "S1", **_fields())
        with pytest.raises(views_ui.SessionCodeExhausted):
            views_ui._create_session(**_fields())
        assert Session.objects.filter(code=PREFIX + "S1").count() == 1, "no duplicate rows"
        transaction.set_rollback(True)


def test_sessions_view_reports_the_bound_as_a_form_error(migrated, actors, monkeypatch):
    with transaction.atomic():
        Session.objects.create(code=PREFIX + "S1", **_fields(course=PREFIX + "Blocker"))
        monkeypatch.setattr(views_ui, "_next_session_code", lambda: PREFIX + "S1")
        response = _client(actors["admin"]).post(reverse("ui:sessions"), {
            "course": PREFIX + "Course", "duration_min": "60",
            "section_ids": PREFIX + "SEC"})
        assert response.status_code == 200, "a form error, not a 500"
        assert "Session not created" in response.content.decode()
        assert not Session.objects.filter(course=PREFIX + "Course").exists()
        transaction.set_rollback(True)


def test_sessions_view_creates_under_the_derived_code(migrated, actors):
    with transaction.atomic():
        before = views_ui._next_session_code()
        response = _client(actors["admin"]).post(reverse("ui:sessions"), {
            "course": PREFIX + "Course", "duration_min": "60",
            "section_ids": PREFIX + "SEC"})
        assert response.status_code == 200
        created = Session.objects.get(course=PREFIX + "Course")
        assert created.code == before, "the view stored the derived code, not count()+1"
        assert views_ui._next_session_code() == f"S{int(created.code[1:]) + 1}"
        transaction.set_rollback(True)


# --- #20: publish race ---------------------------------------------------------


def _version(semester, department, state="draft"):
    """A version carrying its own snapshot, so publishing takes the
    'stored repaired snapshot kept' branch and never runs the solver."""
    # P1.3: publish validates the snapshot against Session/Room, so seed them.
    from scheduler.models import Room, Session
    Session.objects.get_or_create(code=PREFIX + "S-PUB", defaults={
        "course": PREFIX + "course", "duration_min": 60,
        "combined_strength": 30, "section_ids": ["SEC"]})
    Room.objects.get_or_create(code=PREFIX + "R1", defaults={
        "capacity": 60, "type": "theory", "home_dept": department})
    # Rows are written while the version is still a draft — the model-level D2
    # guard (audit fix) refuses Assignment writes on a published version.
    version = TimetableVersion.objects.create(semester=semester, department=department, state="draft")
    Assignment.objects.create(version=version, session_id=PREFIX + "S-PUB", day=0,
                              start="09:00", end="10:00", room_id=PREFIX + "R1")
    if state != "draft":
        version.state = state
        version.save(update_fields=["state"])
    return version


def _conflicting_save(monkeypatch):
    """Make the publish flip trip unique_published_per_term, exactly as a second
    admin's publish does. The flip is a conditional queryset UPDATE (audit fix:
    save() + auto_now would move the revision), so the constraint is simulated
    at that seam — the only way to produce a genuine constraint violation
    without a second live connection."""
    from django.db.models.query import QuerySet

    original = QuerySet.update

    def conflict(self, **kwargs):
        if self.model is TimetableVersion and kwargs.get("state") == "published":
            raise IntegrityError("UNIQUE constraint failed: unique_published_per_term")
        return original(self, **kwargs)

    monkeypatch.setattr(QuerySet, "update", conflict)


def test_publish_conflict_is_a_friendly_error_not_a_500(migrated, actors, monkeypatch):
    with transaction.atomic():
        draft = _version(PREFIX + "SEM", PREFIX + "DEPT")
        _conflicting_save(monkeypatch)
        response = _client(actors["admin"]).post(reverse("ui:publish", args=[draft.pk]), follow=True)
        assert response.status_code == 200, "not a 500"
        assert "just completed" in response.content.decode()
        draft.refresh_from_db()
        assert draft.state == "draft", "the atomic block rolled back: nothing half-published"
        assert AuditLog.objects.filter(action="publish_conflict").exists()
        transaction.set_rollback(True)


def test_publish_conflict_follows_the_htmx_convention(migrated, actors, monkeypatch):
    with transaction.atomic():
        draft = _version(PREFIX + "SEM", PREFIX + "DEPT")
        _conflicting_save(monkeypatch)
        response = _client(actors["admin"]).post(reverse("ui:publish", args=[draft.pk]),
                                                HTTP_HX_REQUEST="true")
        assert response.status_code == 204
        assert response["HX-Redirect"] == reverse("ui:publish_page")
        draft.refresh_from_db()
        assert draft.state == "draft"
        transaction.set_rollback(True)


def test_publish_still_supersedes_by_archiving(migrated, actors):
    """The locking rewrite must not disturb archiving-never-deleting."""
    with transaction.atomic():
        previous = _version(PREFIX + "SEM2", PREFIX + "DEPT2", state="published")
        draft = _version(PREFIX + "SEM2", PREFIX + "DEPT2")
        response = _client(actors["admin"]).post(reverse("ui:publish", args=[draft.pk]))
        assert response.status_code == 204
        previous.refresh_from_db()
        draft.refresh_from_db()
        assert (previous.state, draft.state) == ("archived", "published")
        assert TimetableVersion.objects.filter(pk=previous.pk).exists(), "archived, never deleted"
        transaction.set_rollback(True)


def test_row_locking_is_inert_on_sqlite_until_the_postgres_move(migrated):
    """Honest about the half that does not work yet: select_for_update() is a no-op
    on SQLite, so it must (a) not raise there and (b) be asserted as a no-op, not
    claimed as protection. The IntegrityError tests above are what cover us."""
    with transaction.atomic():
        list(TimetableVersion.objects.select_for_update().filter(semester=PREFIX + "SEM3"))
        if connection.vendor == "sqlite":
            assert connection.features.has_select_for_update is False
        else:
            assert connection.features.has_select_for_update is True
        transaction.set_rollback(True)


def test_published_versions_remain_immutable(migrated):
    """D2, untouched by the publish rewrite: a non-draft version is never solved."""
    with transaction.atomic():
        published = TimetableVersion.objects.create(semester=PREFIX + "SEM4",
                                                    department=PREFIX + "DEPT4", state="published")
        with pytest.raises(ValueError):
            solve_and_store(published)
        transaction.set_rollback(True)


# --- #33 / #34: BYOK console ---------------------------------------------------


def _add(client, **overrides):
    data = {"action": "add", "label": PREFIX + "L1", "provider": "openai",
            "model": "gpt-4o-mini", "api_key": "sk-test", "base_url": ""}
    data.update(overrides)
    return client.post(reverse("ui:llm_keys"), data, follow=True)


BAD_BASE_URLS = (
    "http://api.openai.com/v1",                   # plain http
    "http://127.0.0.1:11434/v1",                 # loopback literal
    "http://169.254.169.254/latest/meta-data/",   # cloud metadata
    "file:///etc/passwd",                         # non-http scheme
    "https://user:secret@api.openai.com/v1",     # embedded credentials
    "https://api.openai.com:8443/v1",            # non-standard port
)


@pytest.mark.parametrize("role", ("admin", "hod"))
def test_llm_keys_permitted_for_write_roles(actors, role):
    response = _client(actors[role]).get(reverse("ui:llm_keys"))
    assert response.status_code == 200 and "BYOK" in response.content.decode()


def test_llm_keys_refused_for_a_teacher(actors):
    """Was `is_authenticated` only: any teacher could store a key, make the server
    call out to it and read the reply."""
    assert _client(actors["teacher"]).get(reverse("ui:llm_keys")).status_code == 403
    with transaction.atomic():
        response = _add(_client(actors["teacher"]), base_url="https://api.openai.com/v1")
        assert response.status_code == 403
        assert not LLMCredential.objects.filter(label=PREFIX + "L1").exists()
        transaction.set_rollback(True)


@pytest.mark.parametrize("bad", BAD_BASE_URLS)
def test_bad_base_url_is_rejected_with_a_form_error(actors, bad):
    with transaction.atomic():
        response = _add(_client(actors["admin"]), base_url=bad)
        assert "Base URL not allowed" in response.content.decode(), bad
        assert not LLMCredential.objects.filter(label=PREFIX + "L1").exists(), bad
        transaction.set_rollback(True)


def test_https_provider_url_is_accepted(actors, public_dns):
    with transaction.atomic():
        response = _add(_client(actors["admin"]), base_url="https://api.openai.com/v1")
        assert "Base URL not allowed" not in response.content.decode()
        credential = LLMCredential.objects.get(label=PREFIX + "L1")
        assert credential.base_url == "https://api.openai.com/v1"
        # The accept path went through set_api_key(), so what landed in the column
        # is an envelope - this case must not pass because the write was bypassed.
        assert crypto.looks_like_envelope(credential.api_key)
        transaction.set_rollback(True)


def test_empty_base_url_still_means_the_provider_default(actors):
    """Unchanged behaviour: blank means "the provider's default endpoint", so it is
    never validated (validate_url rejects the empty string)."""
    with transaction.atomic():
        _add(_client(actors["admin"]), base_url="")
        cred = LLMCredential.objects.get(label=PREFIX + "L1")
        assert cred.base_url == ""
        assert crypto.looks_like_envelope(cred.api_key), "stored encrypted, as everywhere else"
        cfg = providers.ProviderConfig(cred.provider, cred.model, cred.api_key, cred.base_url)
        assert cfg.resolved_base_url() == providers.DEFAULT_BASE_URLS["openai"]
        transaction.set_rollback(True)


def test_localhost_llm_is_refused_by_default(actors):
    with transaction.atomic():
        response = _add(_client(actors["admin"]), base_url="http://localhost:11434/v1")
        assert "Base URL not allowed" in response.content.decode()
        transaction.set_rollback(True)


def test_localhost_llm_is_allowed_under_the_explicit_opt_in(actors):
    with override_settings(ALLOW_PRIVATE_LLM_BASE_URL=True), transaction.atomic():
        response = _add(_client(actors["admin"]), base_url="http://localhost:11434/v1")
        assert "Base URL not allowed" not in response.content.decode()
        cred = LLMCredential.objects.get(label=PREFIX + "L1")
        assert cred.base_url == "http://localhost:11434/v1"
        transaction.set_rollback(True)


@pytest.mark.parametrize("bad", ("http://169.254.169.254/latest/meta-data/",
                                 "http://10.0.0.5:8080/v1",
                                 "http://192.168.1.1/v1",
                                 "file:///etc/passwd"))
def test_the_opt_in_does_not_open_metadata_or_rfc1918(actors, bad):
    """The opt-in is loopback-only on purpose: enabling it must not turn the
    operator's flag into the SSRF primitive the default refuses."""
    with override_settings(ALLOW_PRIVATE_LLM_BASE_URL=True), transaction.atomic():
        response = _add(_client(actors["admin"]), base_url=bad)
        assert "Base URL not allowed" in response.content.decode(), bad
        assert not LLMCredential.objects.filter(label=PREFIX + "L1").exists(), bad
        transaction.set_rollback(True)
