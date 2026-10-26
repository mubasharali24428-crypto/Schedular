# Faculty Scheduler

Weekly timetable scheduler for a faculty/department: FastAPI-style Django 5 +
HTMX UI, Django Ninja API, OR-Tools CP-SAT solver, SQLite pilot stack.

## Quickstart (dev)

```
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_mock      # MOCK fixtures only
python manage.py seed_department --dept all   # MOCK CSE+ECE+MECH pilot data (105 sessions, 18 rooms)
python manage.py runserver 127.0.0.1:8001
```

Open `/` (dashboard), `/grid/` (week grid), `/publish/`, `/export/`,
`/reschedule/`, `/import/`, `/llm-keys/` (bring your own AI key).
Or run `scripts/quickstart.sh`.

## Production

```
cp .env.example .env   # set DJANGO_SECRET_KEY (openssl rand -hex 32), DJANGO_DEBUG=0
python manage.py migrate
python manage.py collectstatic --noinput
# same flags as the Dockerfile: 8001, gthread, and a timeout sized for a
# 22.87s college-scale solve (the 30s gunicorn default kills workers mid-solve)
WEB_CONCURRENCY=3 gunicorn config.wsgi -b 0.0.0.0:8001 \
  --worker-class gthread --threads 4 --timeout 120 --graceful-timeout 30 \
  --max-requests 1000 --max-requests-jitter 100 \
  --access-logfile - --error-logfile - --capture-output
```

`DJANGO_SECRET_KEY` is a **runtime** value: `.env` or the container env, never
an image layer and never the repo.

Installs come from the pinned `requirements-lock.txt` (a reviewed resolution of
`requirements.txt`). The image runs non-root (uid 10001, overridable with
`--build-arg APP_UID=$(id -u)` on a Linux host so it can write the bind-mounted
DB) and declares a `/healthz/` HEALTHCHECK.

See `docs/deploy_staging.md`, `docs/runbook.md`, `scripts/deploy.sh`.
Docker: `docker compose up --build` (SQLite bind-mounted at `./db.sqlite3`).

## Ports

**8001, everywhere** — dev `runserver`, gunicorn, the Docker `EXPOSE`, the
compose mapping, and the probes in `scripts/deploy.sh` / `scripts/rollback.sh`
(override with `APP_URL`). The Docker files used to say 8000 while everything
else said 8001; that split is gone.

## Backups

`scripts/backup.sh` — SQLite online backup API (safe with the server running),
`PRAGMA integrity_check` verified, 7 daily + 4 weekly retained, optional
off-box push. `scripts/deploy.sh` calls it before every change; nothing
hot-copies the database any more. Runbook and honest RPO/RTO:
`docs/backups.md`, `docs/dr_runbook.md`.

## Tests

Fast gate (~2.5 min, 100 slow solver-matrix tests deselected — this is the
push/PR gate). `scripts/test_fast.sh` also enforces a 300 s watchdog:

```
python manage.py check
python manage.py makemigrations --check --dry-run
scripts/test_fast.sh
# equivalent: python -m pytest tests_e2e/ solver/ ai/ scheduler/ export/ -q -m "not slow"
```

Full suite including the slow solver matrices/determinism tests (~8 min, CPU
bound; nightly CI only):

```
python -m pytest tests_e2e/ solver/ ai/ scheduler/ export/ -q
```

## AI keys (BYOK)

Any OpenAI-compatible endpoint, Anthropic, or Gemini works: add a key in the
UI at `/llm-keys/`, pick a default, enable "thinking" for reasoning models.
Keys are stored per user, masked in the UI, never committed.

## Docs

`docs/` holds the runbook, security checklist, release/go-no-go checklists,
pilot monitoring and rollback procedures.
