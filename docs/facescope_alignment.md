# FaceScope v2 ↔ Scheduler — Alignment Analysis & Adoption Map

> Written by A0 (unblock session, 2026-09-30). Compares `/Users/user/Face Detection Project/facescope-v2`
> with this repo, records what was adopted, what was deliberately NOT adopted (the moat), and the backlog.

## 1. Side-by-side comparison

| Dimension | FaceScope v2 | Scheduler (before this session) | Verdict |
|---|---|---|---|
| Purpose | Multi-tenant face-recognition attendance | Faculty weekly timetable solving + publishing | Different domains — compare *engineering*, not features |
| Stack | FastAPI + React 18 + TS + Tailwind + PostgreSQL + Redis | Django 5 + HTMX + SQLite + OR-Tools (locked) | Scheduler deliberately locked; alignment at **pattern** level |
| Docs | `ARCHITECTURE.md`, `CLAUDE.md`, `DEPLOYMENT.md` | `AGENTS.md`, `CTO_RULES.md`, `docs/*` (runbook, risk, go/no-go) | Comparable — scheduler is stronger on process |
| Design system | CSS-variable tokens (`--bg-*`, `--text-*`, `--card-*`), light/dark, indigo primary, `.card`/`.stat-*`/status badges | Templates emit Tailwind class names but **no Tailwind was loaded** → `bg-white`, `flex`, `max-w-7xl` etc. rendered unstyled; no dark mode, top-nav only | **Biggest gap — fixed this session** |
| App shell | `Layout.tsx`: fixed sidebar w/ icons + user card + theme toggle; mobile topbar + hamburger + bottom nav | Top `<header>` with 9 text links; no sidebar, no theme, no user block | Fixed this session |
| Auth | JWT (30 min, `jti` revocation) + bcrypt, `/login` `/logout` `/me`, role deps `require_admin`/`require_operator` | **None** — "Auth deferred; fields reserved" in `AppUser`; every view open; admin only behind `/admin/` | Fixed this session (session-auth + roles; deferred-auth upgraded by owner request) |
| Roles | admin / operator / supervisor / viewer | Domain rules say Admin/HR full edit, Teacher zero edit — **unenforced** | Enforced this session (admin/hod write, teacher read-only) |
| Password policy | NIST SP 800-63B: min 10, denylist, no runs/sequences, no email local-part | Django defaults (never configured) | Ported to `AUTH_PASSWORD_VALIDATORS` |
| Rate limiting | Redis sliding window; auth 10/min/IP, fail-open, `RATE_LIMIT_DISABLED` | None | Ported: cache-based login throttle (10/min, fail-open) |
| Audit | `services/audit_service.py`: single writer, no PII, same-transaction, actor+IP | `AuditLog` model existed but writer hardcoded `actor="admin-ui"`, no IP | Writer now records real actor + client IP |
| Health | `/api/health` (liveness) + `/api/ready` (bounded DB/Redis checks) | None | `/healthz` + `/readyz` added |
| Method safety | Mutations only via POST routes | Delete/publish/archive views ran on **GET** (state change bypasss CSRF) | Guarded: POST/DELETE only |
| CI | `.github/workflows/ci.yml` (pytest + alembic round-trip) | None | Added |
| Ops/config | `.env.example`, Docker, nginx TLS, backup script | hardcoded `SECRET_KEY`, `DEBUG=True` | Env-driven settings + `.env.example` |
| Tests | 44+ test modules, pytest-timeout | 170 green (`tests_e2e`, `solver`, `ai`) | Parity — extended with security suite |

## 2. What FaceScope gets right that we copied

1. **Design tokens over ad-hoc styles** — one `:root`/`.dark` token set drives every component; dark mode is a class swap on `<html>`.
2. **The app shell** — sidebar = navigation + identity + session controls in one place; mobile gets a topbar, hamburger drawer and bottom nav.
3. **Security in depth** — nothing is just "open": login, roles, throttle, password policy, audit attribution, health probes.
4. **Fail-open where outages hurt** — FaceScope's rate limiter passes traffic when Redis is down; ours passes when the cache is down. Availability beats throttling.
5. **Audit as a by-product of the request** — actor and IP come from request context, so no caller can forget to record them.
6. **Readiness ≠ liveness** — `/healthz` says the process is up; `/readyz` says the database answers.

## 3. What we deliberately did NOT adopt (the moat)

| FaceScope thing | Why the scheduler keeps its own |
|---|---|
| React + TypeScript SPA | HTMX server rendering ships the pilot 2-3x faster; A3 grid slots stay swappable for React later (2026-09-29 decision) |
| JWT + Redis sessions | Django session auth on SQLite is the stack-locked equivalent; no new libs without A0 sign |
| PostgreSQL + Redis | SQLite is the pilot lock; scaling triggers get a written revisit doc, like `docs/issue9_cp_sat_recommendation.md` |
| Multi-tenancy (`tenant_id` everywhere) | The scheduler's tenant axis is `semester + department`, enforced via `TimetableVersion` unique-published constraint |
| WebSocket live dashboard | Not a pilot requirement — S11 backlog |
| FastAPI service layer | The **solver is the product**: OR-Tools CP-SAT + frozen `Solver.solve(request) -> {assignments, conflicts, score}` never moves |

**Unchanged frozen contracts:** `Session`/`Room`/`ChangeRequest` shapes, `Solver.solve`, `Ingest.extract`, MOCK/OFFICIAL window labels, draft→published→archived, A5-owned `export.build()`, `AppUser` untouched (roles resolve from Django groups — no rework of reserved fields).

## 4. What this session changed (files)

- `static/css/base.css` — FaceScope-style token system + full utility coverage + shell components (light/dark).
- `templates/base.html` — sidebar shell, user/role card, theme toggle, mobile topbar/bottom nav; all `ui:` links, blocks and `messages_oob` preserved.
- `templates/login.html` — FaceScope LoginPage-style centered auth card.
- `templates/requests.html` — filter buttons now actually filter the queue.
- `config/settings.py` — env-driven secrets/hosts/debug, cookie+header hardening, NIST-style password validators, new middleware + context processor.
- `scheduler/security.py` (new) — role resolution, audit context, login/role gate (`SCHED_REQUIRE_LOGIN`), login throttle (fail-open).
- `scheduler/health.py` (new) — `/healthz`, `/readyz`.
- `scheduler/views_ui.py` — audit writer records actor+IP; delete/publish/archive reject GET.
- `scheduler/models_audit.py` + migration — `ip_address` column (audit parity with FaceScope).
- `config/urls.py` — login/logout/health routes.
- `.env.example`, `.github/workflows/ci.yml`, `tests_e2e/test_security_alignment.py`.

## 5. Backlog (S11 — never inside the 50)

1. Template-level hiding of write controls for `teacher` role (server gate already returns 403).
2. Department-scoped authorization (teacher sees own dept only) — needs `AppUser`↔auth link, A1 migration.
3. Redis-backed rate limit + JWT API when the React grid arrives.
4. Retention job for old `AuditLog` rows (FaceScope `retention_service` pattern).
5. Notifications (publish done, conflict found, request waiting) — email/webhook.
6. Lockout-after-N-failed-logins (currently a sliding window only).
7. TLS deployment guide (FaceScope `DEPLOYMENT.md`/nginx pattern) for the pilot server.


