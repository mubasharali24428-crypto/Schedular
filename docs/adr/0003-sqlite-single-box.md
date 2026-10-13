# ADR 0003 — SQLite (WAL) on one box for the pilot

Status: accepted (2026-10-02). Context: `docs/postgres_trigger.md`, `docs/capacity_sizing.md`.

Decision: production stays SQLite with WAL, `busy_timeout=5000`, and IMMEDIATE transactions (the write
lock is taken at BEGIN, which also serialises the audit hash chain). Postgres is trigger-gated: the
`DATABASE_URL` override exists and CI exercises it, but `scripts/backup.sh` exits 3 when it is set
until a `pg_dump` path exists. Consequences: single writer, backups are file-level and WAL-safe.
Re-open when a trigger in `docs/postgres_trigger.md` fires.
