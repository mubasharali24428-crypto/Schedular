# Secrets management (P70 — A5)

> Secrets live in the environment, never in the repo. `.env` is gitignored
> (local dev only); staging/prod use the box's secret store (§3).

## 1. Secret inventory

| var | read at | blank behavior |
|---|---|---|
| `DJANGO_SECRET_KEY` | `config/settings.py` (`_env`) | DEBUG=0: startup `ValueError` (fail-closed); DEBUG=1: insecure scaffold fallback |
| `SCHED_API_TOKEN` | `config/settings.py` (`_env`) → `scheduler/api.py` | all `/api/*` → 401 (fail-closed) |
| `SCHED_WEBHOOK_URL` / `SCHED_WEBHOOK_SECRET` | `config/settings.py` (`_env`) → `scheduler/webhooks.py:20-28` | URL blank: no-send (`False`); URL set + secret blank: `ValueError` (unsigned refused) |

No `EMAIL_HOST_PASSWORD` exists: email is Django default SMTP, no password
configured. Generate values with `openssl rand -hex 32`.

## 2. `.env` workflow (local dev only)

- `.env` is gitignored — NEVER commit it. `.env.example` is the template.
- Django reads `os.environ` directly (no python-dotenv in the locked stack):
  `set -a; source .env; set +a` before `manage.py`/pytest.
- Non-secret `.env.example` vars: `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`,
  `SCHED_REQUIRE_LOGIN`, `SCHED_RATE_LIMIT_DISABLED`, `DJANGO_SSL_REDIRECT`,
  `DJANGO_HSTS_SECONDS` (TLS flags read only when DEBUG=0). The template also
  documents (commented) the optional groups: Postgres (`DATABASE_URL`),
  API/webhook (`SCHED_API_TOKEN`, `SCHED_WEBHOOK_URL`, `SCHED_WEBHOOK_SECRET`),
  TLS/proxy (`SCHED_TRUSTED_PROXIES`, `DJANGO_CSRF_TRUSTED_ORIGINS`), logging
  (`DJANGO_LOG_*`, `DJANGO_ADMINS`, `DJANGO_MANAGERS`), BYOK (`SCHED_LLM_*`,
  `SCHED_CREDENTIAL_KEY`) and deploy-time (`APP_RESTART_CMD`,
  `APP_RESTART_WAIT`, `APP_COMMIT`, `BACKUP_REMOTE`).

### Behind a reverse proxy: set `SCHED_TRUSTED_PROXIES`

L-6. The login throttle, the access log's `ip` and the per-account lockout key on
the client address, which is taken from `X-Forwarded-For` **only** when the
immediate peer (`REMOTE_ADDR`) is listed in `SCHED_TRUSTED_PROXIES` (comma-separated
IPs/CIDRs). With the setting empty — the safe default — every request behind a
proxy looks like it comes from the proxy, so all clients share one throttle bucket
(10 login attempts/minute in total). That fails closed but it is not the behaviour
you want in a pilot: list the proxy, e.g. `SCHED_TRUSTED_PROXIES=10.0.0.10/32`.
Listing a host that is *not* a proxy hands spoofable headers to every caller, so
keep the list to addresses you control.

## 3. Secret store — staging/prod

- Single box (boring rec): systemd `EnvironmentFile=/etc/scheduler.env`,
  perms `0600 root:root`; vars reach the unit's process only.
- Scale-up path: SOPS+age (git-encrypted, key on the box) or cloud KMS —
  adopt only when multi-box/CI needs one source of truth.

## 4. Rotation

1. Generate the new value (`openssl rand -hex 32`).
2. Update the store (EnvironmentFile / vault); keep the old value until restart.
3. Restart the service.
4. Verify: probe 200 (`/healthz`); API callers re-auth.
   `SCHED_API_TOKEN` rotation = brief 401 window for old-token callers
   (documented); ERP callers update their config the same maintenance window.

### 4a. API tokens (per-caller)

`python manage.py api_token issue --label <caller> [--user NAME] [--scopes read] [--days N]`
prints the plaintext once (the DB keeps only sha256). Rotate = issue new, switch the caller,
`api_token revoke <id>`; `api_token list` shows live/expired/revoked. The legacy shared
`SCHED_API_TOKEN` is read-scope only (writes need a scoped token) and rotates only by env + restart (§4) - prefer per-caller tokens.

## 5. Leak response

A committed secret is BURNED: rotate immediately (§4). Git-history scrub is
NOT enough — the value lives on in clones, logs, CI artifacts, backups.
