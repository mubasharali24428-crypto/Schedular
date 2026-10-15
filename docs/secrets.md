# Secrets management (P70 — A5)

> Secrets live in the environment, never in the repo. `.env` is gitignored
> (local dev only); staging/prod use the box's secret store (§3).

## 1. Secret inventory

| var | read at | blank behavior |
|---|---|---|
| `DJANGO_SECRET_KEY` | `config/settings.py:76-81` | DEBUG=0: startup `ValueError` (fail-closed, `settings.py:82-86`); DEBUG=1: insecure scaffold fallback |
| `SCHED_API_TOKEN` | `config/settings.py:204` | all `/api/*` → 401 (fail-closed, `scheduler/api.py:22-25`) |
| `SCHED_WEBHOOK_SECRET` | `config/settings.py` (+ `SCHED_WEBHOOK_URL`); fired from the publish view | + URL set: `ValueError` (unsigned refused, audited as `webhook_failed`, publish still succeeds); no URL: no-send |

No `EMAIL_HOST_PASSWORD` exists: email is Django default SMTP, no password
configured. Generate values with `openssl rand -hex 32`.

## 2. `.env` workflow (local dev only)

- `.env` is gitignored — NEVER commit it. `.env.example` is the template.
- Django reads `os.environ` directly (no python-dotenv in the locked stack):
  `set -a; source .env; set +a` before `manage.py`/pytest.
- Non-secret `.env.example` vars: `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`,
  `SCHED_REQUIRE_LOGIN`, `SCHED_RATE_LIMIT_DISABLED`, `DJANGO_SSL_REDIRECT`,
  `DJANGO_HSTS_SECONDS` (TLS flags read only when DEBUG=0).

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
