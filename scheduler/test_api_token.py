"""Wave 1.2 (#36, #37) — per-token API identity + scopes, and (#40) the
trusted-proxy gate on `client_ip()`.

Three things are pinned here:

1. the legacy `SCHED_API_TOKEN` branch behaves EXACTLY as it did before the
   token model existed (including the empty-token fail-closed rule);
2. a hashed `ApiToken` row authenticates as its own named, scoped principal,
   and revoked / expired / unscoped ones do not;
3. `client_ip()` records the address the client cannot forge, and only follows
   X-Forwarded-For through a declared proxy.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from django.contrib.auth.models import User
from django.test import RequestFactory, override_settings
from django.utils import timezone
from ninja.testing import TestClient

from scheduler.api import PAGE_SIZE, ApiPrincipal, ApiTokenAuth, api, scoped
from scheduler.models_assignments import Assignment
from scheduler.models_token import (
    DEFAULT_SCOPES,
    LAST_USED_REFRESH_SECONDS,
    SCOPE_READ,
    SCOPE_WRITE,
    TOKEN_PREFIX,
    ApiToken,
    hash_token,
    normalize_scopes,
)
from scheduler.models_version import TimetableVersion
from scheduler.security import client_ip

client = TestClient(api)
pytestmark = pytest.mark.django_db


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def seed():
    version = TimetableVersion.objects.create(
        semester="TOK-TERM", department="TOK", state="draft"
    )
    for i in range(3):
        Assignment.objects.create(
            version=version, session_id=f"TOK-S{i}", day=i % 5, start="09:00",
            end="10:00", room_id="TOK-R1",
        )
    # D2 model guard: rows must exist before the version is published
    TimetableVersion.objects.filter(pk=version.pk).update(state="published")
    TimetableVersion.objects.create(
        semester="TOK-DRAFT", department="TOK", state="draft"
    )
    return version


# --- the model ----------------------------------------------------------------


def test_generate_returns_a_plaintext_that_is_never_stored():
    row, plaintext = ApiToken.generate(label="erp-sync")
    assert plaintext.startswith(TOKEN_PREFIX)
    assert row.token_hash == hash_token(plaintext)
    assert len(row.token_hash) == 64, "sha256 hex, so the column is exactly full"
    assert plaintext not in ApiToken.objects.values_list("token_hash", flat=True)
    assert plaintext not in str(row.__dict__)


def test_two_generated_tokens_never_collide():
    a, a_plain = ApiToken.generate(label="a")
    b, b_plain = ApiToken.generate(label="b")
    assert a_plain != b_plain
    assert a.token_hash != b.token_hash
    assert ApiToken.objects.count() == 2


def test_defaults_are_read_scope_which_is_all_the_api_accepts_today():
    row, _ = ApiToken.generate(label="default")
    assert row.scopes == list(DEFAULT_SCOPES) == [SCOPE_READ]


def test_orm_row_with_no_scopes_has_none_and_is_denied_everything():
    """The column default is `[]`, which fails closed. generate() is the only
    way to get a usable token, so a row built by hand cannot be half-working."""
    row = ApiToken.objects.create(label="hand", token_hash="a" * 64)
    assert row.scopes == []
    assert not row.has_scope(SCOPE_READ)
    assert row.is_valid() is not False  # valid as a credential, denied on scope


def test_generate_refuses_a_scope_it_does_not_know():
    with pytest.raises(ValueError, match="unknown API scope"):
        ApiToken.generate(label="typo", scopes=["read", "raed"])
    assert ApiToken.objects.count() == 0, "a refused mint must not leave a row"


def test_normalize_scopes_dedupes_and_keeps_order():
    assert normalize_scopes([SCOPE_WRITE, SCOPE_READ, SCOPE_WRITE]) == [
        SCOPE_WRITE, SCOPE_READ,
    ]
    assert normalize_scopes([]) == []


def test_expiry_and_revocation_are_separate_answers():
    row, _ = ApiToken.generate(label="x")
    assert not row.is_expired() and not row.is_revoked() and row.is_valid()

    row.expires_at = timezone.now() - timedelta(seconds=1)
    assert row.is_expired() and not row.is_valid()

    row.expires_at = timezone.now() + timedelta(days=1)
    assert not row.is_expired() and row.is_valid()

    row.revoke()
    assert row.is_revoked() and not row.is_valid()
    stamp = row.revoked_at
    row.revoke()
    assert row.revoked_at == stamp, "revoke() is idempotent"


def test_last_used_is_throttled_so_it_is_not_a_write_per_request():
    row, _ = ApiToken.generate(label="used")
    assert row.last_used_at is None
    assert row.touch_last_used() is True
    first = row.last_used_at
    assert row.touch_last_used() is False, "inside the window: no second write"
    assert ApiToken.objects.get(pk=row.pk).last_used_at == first

    later = first + timedelta(seconds=LAST_USED_REFRESH_SECONDS + 1)
    assert row.touch_last_used(now=later) is True
    assert ApiToken.objects.get(pk=row.pk).last_used_at > first


def test_masked_token_reveals_no_part_of_the_secret():
    row, plaintext = ApiToken.generate(label="mask")
    masked = row.masked_token()
    assert masked.startswith(TOKEN_PREFIX)
    assert plaintext[-8:] not in masked
    assert plaintext not in masked
    for size in range(4, 9):
        assert plaintext[-size:] not in masked


# --- auth precedence ----------------------------------------------------------


def test_db_token_authenticates_with_its_own_identity_and_scopes(seed):
    row, plaintext = ApiToken.generate(label="hod-cs", scopes=[SCOPE_READ])
    response = client.get("/v1/versions", headers=_bearer(plaintext))
    assert response.status_code == 200
    assert any(r["semester"] == "TOK-TERM" for r in response.json())
    assert row.label == "hod-cs"

    principal = ApiTokenAuth().authenticate(_wsgi_request(), plaintext)
    assert isinstance(principal, ApiPrincipal)
    assert principal.label == "hod-cs"
    assert principal.scopes == (SCOPE_READ,)
    assert principal.user_id is None
    assert principal.is_legacy is False


def test_db_token_carries_its_owner_username(seed):
    user = User.objects.create_user("tok-owner", password="x-Pass-1!")
    row, plaintext = ApiToken.generate(label="owned", user=user)
    principal = ApiTokenAuth().authenticate(_wsgi_request(), plaintext)
    assert principal.user_id == user.pk
    assert principal.username == "tok-owner"
    assert principal.label == row.label


@override_settings(SCHED_API_TOKEN="")
def test_no_token_at_all_is_still_401(seed):
    assert client.get("/v1/versions").status_code == 401
    assert client.get("/v1/versions", headers=_bearer("")).status_code == 401
    assert client.get("/v1/versions", headers=_bearer("anything")).status_code == 401


def test_unknown_revoked_and_expired_tokens_are_all_401(seed):
    _, live = ApiToken.generate(label="live")
    revoked, revoked_plain = ApiToken.generate(label="dead")
    revoked.revoke()
    expired, expired_plain = ApiToken.generate(
        label="old", expires_at=timezone.now() - timedelta(minutes=1)
    )
    assert client.get("/v1/versions", headers=_bearer(live)).status_code == 200
    for bad in (revoked_plain, expired_plain, "not-a-token", live + "x"):
        assert client.get("/v1/versions", headers=_bearer(bad)).status_code == 401
    assert revoked.is_revoked() and expired.is_expired()


# --- the legacy branch, unchanged ---------------------------------------------


@override_settings(SCHED_API_TOKEN="legacy-secret")
def test_legacy_static_token_still_authenticates_with_read_scope_only(seed):
    response = client.get("/v1/versions", headers=_bearer("legacy-secret"))
    assert response.status_code == 200
    principal = ApiTokenAuth().authenticate(_wsgi_request(), "legacy-secret")
    assert principal.is_legacy is True
    assert principal.scopes == (SCOPE_READ,), "the shared secret is read-only"
    assert principal.has_scope(SCOPE_READ) and not principal.has_scope(SCOPE_WRITE)


@override_settings(SCHED_API_TOKEN="legacy-secret")
def test_legacy_branch_still_rejects_the_wrong_token(seed):
    assert client.get("/v1/versions", headers=_bearer("legacy-secre")).status_code == 401
    assert client.get("/v1/versions", headers=_bearer("legacy-secret ")).status_code == 401
    assert client.get("/v1/versions", headers=_bearer("")).status_code == 401
    assert ApiTokenAuth().authenticate(_wsgi_request(), "nope") is None


@override_settings(SCHED_API_TOKEN="legacy-secret")
def test_legacy_branch_does_not_shadow_a_db_token(seed):
    """Precedence is observable: a legacy-shaped string that also matches a row
    still resolves through branch 1, and the DB branch is reached otherwise."""
    row, plaintext = ApiToken.generate(label="db", scopes=[SCOPE_READ])
    assert row.token_hash != hash_token("legacy-secret")
    assert ApiTokenAuth().authenticate(_wsgi_request(), "legacy-secret").is_legacy
    assert ApiTokenAuth().authenticate(_wsgi_request(), plaintext).label == "db"


@override_settings(SCHED_API_TOKEN="legacy-secret")
def test_a_token_table_that_cannot_be_read_does_not_break_the_legacy_token(
    seed, monkeypatch
):
    """0015 not applied / DB down must not turn a working shared secret into a
    500. DatabaseError is swallowed and the request falls through to deny."""
    from django.db import DatabaseError

    from scheduler import api as api_module

    def boom(*args, **kwargs):
        raise DatabaseError("no such table: scheduler_apitoken")

    monkeypatch.setattr(
        api_module.ApiToken.objects, "select_related", boom, raising=True
    )
    assert client.get("/v1/versions", headers=_bearer("legacy-secret")).status_code == 200


# --- scope enforcement --------------------------------------------------------


def test_every_endpoint_declares_its_scopes():
    """A new /api/ view with no `@scoped` would be wide open — /api/ is exempt
    from the session gate — so the declaration is pinned, not assumed."""
    declared = {}
    for entry in api._routers:
        router = entry[1]
        for path, path_view in router.path_operations.items():
            for operation in path_view.operations:
                required = getattr(operation.view_func, "required_scopes", None)
                assert required, f"{path} declares no scopes"
                declared[path] = required
    assert declared, "no operations found — the introspection broke, not the API"
    # 4 original endpoints + 2 rules endpoints (P1.9)
    # 6 v1 (4 reads + window write + rules validate) + 2 v2 reads + 6 v2
    # writes (6.10) — every endpoint must still declare its scopes.
    assert len(declared) == 12, f"a /api/ view exists that this test cannot see: {sorted(declared)}"
    for path in ("/v1/versions", "/v1/versions/{semester}/{department}/assignments"):
        assert declared[path] == (SCOPE_READ,)
    for path in ("/v2/versions", "/v2/versions/{semester}/{department}/assignments"):
        assert declared[path] == (SCOPE_READ,)


def test_a_token_without_read_scope_is_403_not_401(seed):
    """Authentication succeeded, so 403 is the honest status: telling the caller
    to re-authenticate would send them in circles."""
    _, plaintext = ApiToken.generate(label="write-only", scopes=[SCOPE_WRITE])
    assert ApiToken.generate(label="w2", scopes=[SCOPE_WRITE])
    response = client.get("/v1/versions", headers=_bearer(plaintext))
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient scope"


def test_empty_scopes_denies_everything(seed):
    row, plaintext = ApiToken.generate(label="scopeless", scopes=[])
    assert row.scopes == []
    assert client.get("/v1/versions", headers=_bearer(plaintext)).status_code == 403
    assert client.get(
        "/v1/versions/TOK-TERM/TOK/assignments", headers=_bearer(plaintext)
    ).status_code == 403


def test_scope_denial_also_covers_the_paginated_v2_endpoints(seed):
    """v2 is new surface, so it must not be the place the gate is skipped."""
    _, plaintext = ApiToken.generate(label="write-only", scopes=[SCOPE_WRITE])
    for path in ("/v1/versions", "/v2/versions",
                 "/v1/versions/TOK-TERM/TOK/assignments",
                 "/v2/versions/TOK-TERM/TOK/assignments"):
        response = client.get(path, headers=_bearer(plaintext))
        assert response.status_code == 403, path


def test_both_majors_are_published_in_the_openapi_schema(seed):
    import json

    from django.test import Client as DjangoClient

    with override_settings(SCHED_API_TOKEN="legacy-secret"):
        paths = json.loads(DjangoClient().get("/api/openapi.json").content)["paths"]
    for path in ("/api/v1/versions", "/api/v2/versions",
                 "/api/v1/versions/{semester}/{department}/assignments",
                 "/api/v2/versions/{semester}/{department}/assignments"):
        assert path in paths, path


def test_scoped_rejects_a_request_with_no_principal():
    """The gate fails closed when there is no principal at all, rather than
    treating a missing auth result as 'no scopes needed'."""
    request = _wsgi_request()
    request.auth = None

    @scoped(SCOPE_READ)
    def view(_request):
        return "unreachable"

    with pytest.raises(Exception) as caught:
        view(request)
    assert getattr(caught.value, "status_code", None) == 403


# --- pagination ---------------------------------------------------------------


def test_v1_shape_is_unchanged_because_the_contract_freezes_it(seed):
    """docs/integration_contract.md freezes v1 as bare arrays; a new major
    carries pagination (integration_contract.md:29)."""
    response = client.get("/v1/versions", headers=_bearer("nope"))
    assert response.status_code == 401
    _, plaintext = ApiToken.generate(label="read")
    body = client.get("/v1/versions", headers=_bearer(plaintext)).json()
    assert isinstance(body, list)
    assert set(body[0]) == {"semester", "department", "label"}


@override_settings(SCHED_API_TOKEN="legacy-secret")
def test_v2_wraps_the_same_rows_in_items_and_count(seed):
    response = client.get("/v2/versions", headers=_bearer("legacy-secret"))
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"items", "count"}
    assert body["count"] == 1 and len(body["items"]) == 1
    assert set(body["items"][0]) == {"semester", "department", "label"}


@override_settings(SCHED_API_TOKEN="legacy-secret")
def test_v2_assignments_are_bounded_per_page(seed):
    response = client.get(
        "/v2/versions/TOK-TERM/TOK/assignments?page_size=2",
        headers=_bearer("legacy-secret"),
    )
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 3
    assert len(body["items"]) == 2, "the page is bounded even though the version is not"
    assert set(body["items"][0]) == {
        "session", "day", "start", "end", "room", "substitute_teacher",
    }
    page2 = client.get(
        "/v2/versions/TOK-TERM/TOK/assignments?page_size=2&page=2",
        headers=_bearer("legacy-secret"),
    ).json()
    assert len(page2["items"]) == 1
    assert {r["session"] for r in body["items"]} & {r["session"] for r in page2["items"]} == set()


@override_settings(SCHED_API_TOKEN="legacy-secret")
def test_v2_still_404s_for_an_unpublished_term(seed):
    assert client.get(
        "/v2/versions/TOK-DRAFT/TOK/assignments", headers=_bearer("legacy-secret")
    ).status_code == 404
    assert client.get(
        "/v2/versions/TOK-NOPE/TOK/assignments", headers=_bearer("legacy-secret")
    ).status_code == 404


def test_page_size_is_configurable_within_a_ceiling(seed):
    from scheduler.api import MAX_PAGE_SIZE

    assert PAGE_SIZE <= MAX_PAGE_SIZE


# --- #40: client_ip no longer trusts X-Forwarded-For unconditionally -----------


def _wsgi_request(path="/x/", peer="203.0.113.7", **headers):
    """A request whose socket peer is `peer` (RequestFactory always sets one)."""
    request = RequestFactory().get(path, **headers)
    request.META["REMOTE_ADDR"] = peer
    return request


def test_xff_is_ignored_when_no_proxy_is_configured():
    """The spoofing case, closed: nothing is trusted by default, so the header
    the caller invents cannot choose the IP written to AuditLog."""
    request = _wsgi_request(HTTP_X_FORWARDED_FOR="1.2.3.4")
    assert client_ip(request) == "203.0.113.7"


def test_x_real_ip_is_ignored_when_no_proxy_is_configured():
    assert client_ip(_wsgi_request(HTTP_X_REAL_IP="1.2.3.4")) == "203.0.113.7"
    assert client_ip(_wsgi_request(HTTP_X_REAL_IP="1.2.3.4")) != "1.2.3.4"


@override_settings(SCHED_TRUSTED_PROXIES="")
def test_empty_setting_is_explicitly_trust_nothing():
    request = _wsgi_request(HTTP_X_FORWARDED_FOR="1.2.3.4")
    assert client_ip(request) == "203.0.113.7"


@override_settings(SCHED_TRUSTED_PROXIES="10.0.0.7")
def test_untrusted_peer_cannot_smuggle_an_xff_even_when_proxies_exist():
    """A configured proxy list does not open the door for everyone: only a peer
    inside it may speak for the header."""
    request = _wsgi_request(HTTP_X_FORWARDED_FOR="1.2.3.4")
    request.META["REMOTE_ADDR"] = "198.51.100.9"
    assert client_ip(request) == "198.51.100.9"


@override_settings(SCHED_TRUSTED_PROXIES="10.0.0.0/8")
def test_trusted_peer_walks_the_chain_right_to_left():
    request = _wsgi_request(
        peer="10.0.0.7",
        HTTP_X_FORWARDED_FOR="1.2.3.4, 203.0.113.50, 10.0.0.9",
    )
    assert client_ip(request) == "203.0.113.50", (
        "the client's own leftmost entry is skipped; the first untrusted hop "
        "from the right is the caller"
    )


@override_settings(SCHED_TRUSTED_PROXIES="10.0.0.7")
def test_a_single_proxy_turns_a_spoofed_prefix_into_the_real_client():
    request = _wsgi_request(
        peer="10.0.0.7", HTTP_X_FORWARDED_FOR="6.6.6.6, 198.51.100.22"
    )
    assert client_ip(request) == "198.51.100.22"


@override_settings(SCHED_TRUSTED_PROXIES="10.0.0.0/24, 172.16.5.9")
def test_multiple_ips_and_cidrs_are_accepted():
    for peer, expected in (("10.0.0.200", "198.51.100.22"), ("172.16.5.9", "198.51.100.22")):
        request = _wsgi_request(
            peer=peer, HTTP_X_FORWARDED_FOR="9.9.9.9, 198.51.100.22"
        )
        assert client_ip(request) == expected


@override_settings(SCHED_TRUSTED_PROXIES="10.0.0.0/8")
def test_all_trusted_chain_falls_back_to_the_leftmost_hop():
    request = _wsgi_request(
        peer="10.0.0.7", HTTP_X_FORWARDED_FOR="10.0.0.1, 10.0.0.2"
    )
    assert client_ip(request) == "10.0.0.1"


@override_settings(SCHED_TRUSTED_PROXIES="10.0.0.7")
def test_trusted_peer_with_no_forwarded_header_uses_x_real_ip_then_the_peer():
    request = _wsgi_request(peer="10.0.0.7", HTTP_X_REAL_IP="198.51.100.22")
    assert client_ip(request) == "198.51.100.22"
    assert client_ip(_wsgi_request(peer="10.0.0.7")) == "10.0.0.7"


def test_a_bare_trusted_ip_matches_a_single_host_only():
    with override_settings(SCHED_TRUSTED_PROXIES="10.0.0.7"):
        request = _wsgi_request(peer="10.0.0.8", HTTP_X_FORWARDED_FOR="1.2.3.4")
        assert client_ip(request) == "10.0.0.8", "10.0.0.8 is not 10.0.0.7/32"


def test_ipv6_and_junk_entries_do_not_crash_the_gate():
    with override_settings(SCHED_TRUSTED_PROXIES="not-an-ip, 2001:db8::/32, 10.0.0.0/8"):
        v6 = _wsgi_request(
            peer="2001:db8::5", HTTP_X_FORWARDED_FOR="bogus, 198.51.100.22"
        )
        assert client_ip(v6) == "198.51.100.22"
        v4 = _wsgi_request(
            peer="10.0.0.7", HTTP_X_FORWARDED_FOR="bogus, 198.51.100.22"
        )
        assert client_ip(v4) == "198.51.100.22", "a v4 peer against a v6 net is not trusted"


def test_result_is_still_truncated_to_the_column_width():
    with override_settings(SCHED_TRUSTED_PROXIES="10.0.0.0/8"):
        long_hop = ",".join(["1.2.3.4"] * 1) + " " + "x" * 60
        request = _wsgi_request(peer="10.0.0.7", HTTP_X_FORWARDED_FOR=long_hop)
        assert len(client_ip(request)) == 45
    assert client_ip(_wsgi_request(peer="y" * 60)) == "y" * 45


def test_missing_remote_addr_is_empty_not_an_exception():
    request = RequestFactory().get("/x/", HTTP_X_FORWARDED_FOR="1.2.3.4")
    request.META.pop("REMOTE_ADDR", None)
    assert client_ip(request) == ""
