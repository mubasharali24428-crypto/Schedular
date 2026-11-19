# Staging deploy (P64 — single box, prod-env-var profile)

> Staging = this box (SQLite + runserver) under prod env vars. No Docker,
> no gunicorn, no new libs/services. Staging proves the profile, not the iron.

## 1. Env file (`staging.env` — operator-created, EXAMPLE values, never committed)

```sh
DJANGO_SECRET_KEY=EXAMPLE-9f2c7a4e1b5d8f03a6c9e2b7d4f1a8c5e3b0d6f9a2c4e (REQUIRED, >=32 chars; gen: openssl rand -hex 32)
DJANGO_DEBUG=0
DJANGO_ALLOWED_HOSTS=EXAMPLE-staging-host,10.0.0.5 (real host/IP)
SCHED_REQUIRE_LOGIN=1 (default on when DEBUG=0; explicit wins)
SCHED_API_TOKEN= (blank = API disabled: every /api/* 401s, fail-closed)
SCHED_WEBHOOK_URL= (blank = webhook disabled: fire_publish no-sends False)
SCHED_WEBHOOK_SECRET= (blank + URL set = ValueError, unsigned refused)
DJANGO_HSTS_SECONDS=0 (P63 opt-out: internal plain-HTTP host; default 1yr would force HTTPS in browsers)
DJANGO_SSL_REDIRECT=0 (plain HTTP has no TLS to redirect to; keep 1 only behind a TLS proxy)
```

## 1a. Deployability check (read-only diagnostic)

```sh
APP_RESTART_CMD="sudo systemctl restart scheduler" scripts/deploy.sh --check
```

Validates without changing anything: `.env` present and parseable, `DJANGO_DEBUG=0`,
`DJANGO_SECRET_KEY` >= 32 chars, `APP_RESTART_CMD` set, `manage.py check` green, no
model drift (`makemigrations --check`), and the database answers (pending migrations
are reported, never applied). Failures are labeled `FAIL (config)` / `FAIL (repo)` /
`FAIL (db)` so the fix is obvious. Run it after any env change and before the first
real deploy.

## 1b. Human inputs (only the operator can supply these)

| input | where it goes | notes |
|---|---|---|
| `DJANGO_SECRET_KEY` | `.env` | `openssl rand -hex 32`; never reuse another system's |
| real host/IP | `DJANGO_ALLOWED_HOSTS` | e.g. `scheduler.dept.example.edu` |
| `APP_RESTART_CMD` | operator shell (or `.env`) | required by `scripts/deploy.sh`; e.g. `sudo systemctl restart scheduler` |
| TLS decision | `DJANGO_SSL_REDIRECT` / `DJANGO_HSTS_SECONDS` | keep 1/1 behind HTTPS; set 0/0 for internal plain HTTP |
| `SCHED_API_TOKEN` (optional) | `.env` | only if the ERP pulls `/api/*`; blank = API off (fail-closed) |
| `SCHED_WEBHOOK_URL` + `SCHED_WEBHOOK_SECRET` (optional) | `.env` | only if the ERP wants publish pushes; URL without secret refuses to send |
| host access | — | `deploy.sh` itself needs no root; the restart command may |

## 2. Bring-up

```sh
set -a; source staging.env; set +a
python manage.py migrate && python manage.py seed_mock (idempotent MOCK fixtures)
python manage.py runserver 127.0.0.1:8001
```

First admin via the P40 wizard: open `/setup/` (reachable pre-login ONLY
while zero superusers exist) — never `createsuperuser --noinput` here.

## 3. Smoke (proves the prod profile serves + gates)

```sh
pytest tests_e2e/test_staging_smoke.py -q
python manage.py check
```

## 4. Blank-token posture (fail-safe defaults)

| blank setting | behavior |
|---|---|
| `SCHED_API_TOKEN` | all `/api/*` → 401 (fail-closed until configured) |
| `SCHED_WEBHOOK_URL` | `fire_publish` returns False, nothing sent |
| `SCHED_WEBHOOK_SECRET` (+ URL set) | `ValueError` — unsigned webhooks refused |

## 5. Ports and the Docker profile

One port project-wide: **8001**. `runserver`, the Dockerfile `CMD`, the compose
mapping and the `scripts/deploy.sh` / `scripts/rollback.sh` probes all use it;
the scripts honour `APP_URL` if the box moves. (The Docker files used to say
8000 while everything else said 8001 — that inconsistency is closed.)

Docker is a *separate* profile from this staging recipe, and differs in three
ways that matter:

- `DJANGO_SECRET_KEY` is supplied at **runtime** (`env_file: .env`). The image
  bakes only a throwaway build-stage value, used to satisfy the `>=32 chars`
  check for `collectstatic`; it is not in any published layer.
- The container runs as a non-root user (uid/gid 10001 by default). On a Linux
  host build with `--build-arg APP_UID=$(id -u) --build-arg APP_GID=$(id -g)` so
  it can write the bind-mounted `db.sqlite3`.
- gunicorn runs with `--worker-class gthread --threads 4 --timeout 120 --graceful-timeout 600`
  and a `WEB_CONCURRENCY`-driven worker count. Under `gthread`, `--timeout` only reaps a
  wedged worker (it does not bound a solve); `--graceful-timeout` is how long a stop or
  restart waits for an in-flight publish, and compose's `stop_grace_period` (630s) must stay
  above it (`docs/capacity_sizing.md`, "Container timeouts").

## 6. Teardown

Ctrl-C runserver, then fresh shell (vars unset) or `unset DJANGO_SECRET_KEY
DJANGO_DEBUG DJANGO_ALLOWED_HOSTS SCHED_REQUIRE_LOGIN SCHED_API_TOKEN
SCHED_WEBHOOK_URL SCHED_WEBHOOK_SECRET DJANGO_HSTS_SECONDS DJANGO_SSL_REDIRECT`;
delete the `staging.env` copy if it leaves the box. Dev loop resumes at
`DJANGO_DEBUG=1` defaults (gate off, unchanged).

## 7. Batch 2 preflight record (2026-11-19)

Read-only `scripts/deploy.sh --check` on the dev box with a local `.env`
(`DJANGO_SECRET_KEY` ≥ 32 chars, `DJANGO_DEBUG=0`, `APP_RESTART_CMD` set to a
no-op `:` for diagnostic-only mode):

| Check | Typical outcome |
|-------|-----------------|
| `.env` present + parsed | PASS |
| `DJANGO_DEBUG=0` | PASS |
| `manage.py check` | PASS (use `SCHED_PYTHON` when system `python3` lacks Django) |
| `makemigrations --check` | PASS |
| DB reachable | PASS if `db.sqlite3` exists; otherwise pending migrate noted |

**Gaps before a real host deploy** (human): real `DJANGO_ALLOWED_HOSTS`, a real
`APP_RESTART_CMD` (e.g. `systemctl restart scheduler`), optional
`SCHED_API_TOKEN` / webhook vars, TLS/HSTS vars per §1.

**Pilot import rehearsal** (no writes): `scripts/pilot_dry_run.sh` — pinned by
`tests_e2e/test_pilot_dry_run_script.py`. Human CSVs: pass paths as arguments.
