# Faculty Scheduler — production image.
#
# Fix #2 (latent production outage): gunicorn shipped with NO --timeout, so the
# arbiter fell back to its 30s default. A college-scale publish solves in 22.87s
# (bench/bench-history.jsonl, case gen-large-41; docs/capacity_sizing.md) —
# 24% headroom, solve-only, before WSGI overhead and the DB write. Past ~300
# sessions the worker is SIGKILLed MID-SOLVE; three workers, three concurrent
# publishes, whole box gone. The timeouts below are sized from that number.
# (2026-10-23 correction: under the gthread class used below, --timeout does NOT bound a solve —
# see the CMD notes; --graceful-timeout is the limit that matters.)
#
# Also fixed here: non-root runtime, no secret baked into a layer, healthcheck.

# ---------------------------------------------------------------------------
# Stage 1 — build: resolve the locked dependency set + collect static files.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# requirements-lock.txt is the reviewed, fully-pinned resolution of
# requirements.txt: every pin satisfies its range in requirements.txt and
# resolves on PyPI, so the image is reproducible per commit. Regenerate with
# `pip-compile requirements.txt` whenever the range file changes.
COPY requirements-lock.txt ./
RUN python -m venv /opt/venv \
 && /opt/venv/bin/pip install --no-cache-dir --disable-pip-version-check \
        -r requirements-lock.txt

COPY . ./

# THROWAWAY build-stage key — this is NOT a runtime secret.
# settings.py refuses to boot with DJANGO_DEBUG=0 unless DJANGO_SECRET_KEY is
# >= 32 chars, and collectstatic must load settings. The value below lives only
# in a RUN layer of THIS stage; stage 2 starts from a clean base, so the
# published image contains no key material at all (this is why the build is
# multi-stage rather than single). DJANGO_SECRET_KEY MUST be supplied at
# RUNTIME — docker-compose.yml `env_file: .env`, or the container env — and is
# never baked into an image layer.
# check=skip=SecretsUsedInArgOrEnv — the linter matches on the NAME
# COLLECTSTATIC_SECRET_KEY. The value is a constant fake written here in
# plaintext on purpose; there is no secret to leak. Do NOT 'fix' this by
# passing a real key — that is the exact leak this stage exists to avoid.
ARG COLLECTSTATIC_SECRET_KEY=collectstatic-build-stage-only-not-a-secret-000000
RUN DJANGO_SECRET_KEY="${COLLECTSTATIC_SECRET_KEY}" \
    DJANGO_DEBUG=0 \
    DJANGO_SSL_REDIRECT=0 \
    /opt/venv/bin/python manage.py collectstatic --noinput

# ---------------------------------------------------------------------------
# Stage 2 — runtime: venv + app + collected static. No build tooling, no key.
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}" \
    DJANGO_SETTINGS_MODULE=config.settings \
    WEB_CONCURRENCY=3

# gunicorn derives its worker count from WEB_CONCURRENCY whenever --workers is
# not passed, so concurrency is overridable per deploy (WEB_CONCURRENCY=6
# docker compose up) without rebuilding the image.
#
# Non-root. db.sqlite3 arrives as a host bind mount; on Linux hosts build with
# --build-arg APP_UID=$(id -u) --build-arg APP_GID=$(id -g) so the process owns
# the mounted file. Default 10001/10001 (never collides with the host user).
ARG APP_UID=10001
ARG APP_GID=10001
RUN groupadd --gid "${APP_GID}" app \
 && useradd --uid "${APP_UID}" --gid "${APP_GID}" --create-home \
            --shell /usr/sbin/nologin app

COPY --from=build /opt/venv /opt/venv

WORKDIR /app
# --chown covers the app tree AND STATIC_ROOT (BASE_DIR/"staticfiles"), so the
# runtime user can read collected assets and re-run collectstatic in place.
COPY --from=build --chown=app:app /app /app
# WORKDIR created /app as root; COPY --chown owns its contents, not the
# existing directory. Django needs to create .cache and logs at runtime.
RUN chown app:app /app

USER app:app

EXPOSE 8001

# /healthz/ is exempt from the session gate (scheduler/security.py
# EXEMPT_PREFIXES), so this probes anonymously. The Host header is pinned to
# localhost: otherwise a deploy with DJANGO_ALLOWED_HOSTS=<public name> only
# would 400 here and mark a perfectly healthy container unhealthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request as u; r=u.urlopen(u.Request('http://127.0.0.1:8001/healthz/', headers={'Host':'localhost'}), timeout=4); raise SystemExit(0 if r.getcode()==200 else 1)"

# --timeout 120            NOT a solve limit under gthread: the worker's main thread keeps heartbeating
#                          while request threads work, so this only reaps a wedged worker. Tested
#                          2026-10-23 with the real 300-session solve: `--timeout 8` on gthread -> 200
#                          after 23s; the same app on the sync class was killed at 8s (WORKER TIMEOUT).
# --graceful-timeout 600   THE limit on an in-flight publish: how long SIGTERM (deploy, restart,
#                          rollback) waits for it before SIGKILL. Publish re-solves the WHOLE database;
#                          measured 23s@300, 72s@450, 141s@600, 333s@900 sessions (docs/capacity_sizing.md).
#                          600s covers 900 sessions on a host ~1.75x slower than the dev box (the CI runner
#                          is 1.25-1.76x). Was 60 (~400 sessions), was 30. docker-compose.yml
#                          `stop_grace_period` must stay above this or docker SIGKILLs first (pinned in
#                          tests_e2e/test_gunicorn_timeouts.py). Drill: docs/runbook.md, "SIGTERM drill".
# --worker-class gthread   publish is blocking CP-SAT work; threads keep health
# --threads 4              probes and static serving responsive behind a publish.
# --max-requests 1000      recycle workers to bound any leak. Jitter 100 stops
# --max-requests-jitter    all workers recycling on the same request.
# --access-logfile -       the old CMD wrote NO access log and NO error log;
# --error-logfile -        both now go to stdout/stderr for `docker logs`.
# --capture-output         fold stray prints into the gunicorn error stream.
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8001", "--worker-class", "gthread", "--threads", "4", "--timeout", "120", "--graceful-timeout", "600", "--max-requests", "1000", "--max-requests-jitter", "100", "--access-logfile", "-", "--error-logfile", "-", "--capture-output"]
