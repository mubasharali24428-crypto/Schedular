# Faculty Scheduler

Weekly timetable scheduler for a faculty/department: FastAPI-style Django 5 +
HTMX UI, Django Ninja API, OR-Tools CP-SAT solver, SQLite pilot stack.

## Quickstart (dev)

```
pip install -r requirements-dev.txt   # runtime + pytest/ruff for the test suite
python manage.py migrate
python manage.py seed_mock      # MOCK fixtures only
python manage.py seed_department --dept all   # MOCK CSE+ECE+MECH pilot data (105 sessions, 18 rooms)
python manage.py seed_faculty_rooms           # 7 first-floor rooms + 5 labs (MOCK 11:00-17:30)
python manage.py seed_nust_fall2026 --solve   # realistic 2026-FALL data (306 sessions, CSE+ECE) — see docs/nust_fall2026_dataset.md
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

Install the test tools with `pip install -r requirements-dev.txt`; the pinned
resolutions remain in `requirements-lock.txt` (the image installs only that).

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

Chat at `/assistant/` streams replies over SSE and has a working Stop button;
partial replies are discarded. All three chat entry points (`/assistant/`, the
`/llm-keys/` try-it box and the legacy `POST /ai/ai/` `chat_with_ai` action)
share one limit/cooldown/daily-budget policy (`SCHED_LLM_DAILY_CALLS`, default
200). The legacy action answers with `Deprecation: true` and a successor link.

## Retention and rehearsal

Archived assistant conversations are kept forever by default. Opt in with
`SCHED_CONVERSATION_RETENTION_DAYS`, then prune manually or from cron:

```
python manage.py prune_conversations --days 90            # dry run
python manage.py prune_conversations --days 90 --confirm  # delete eligible rows
```

`rehearse_week` exercises the whole publish path without touching the live
semester: it targets a `rehearsal-*` term, solves one department, publishes,
reads the snapshot back through `/api/v2`, and writes CSV/ICS evidence. It
refuses active webhooks unless `--allow-webhooks`, sends no teacher
notifications unless `--notify`, and archives its snapshot after verification
unless `--keep-published`.

```
python manage.py rehearse_week --department CSE --out /tmp/rehearsal
```

## Docs

`docs/` holds the runbook, security checklist, release/go-no-go checklists,
pilot monitoring and rollback procedures.
