# Security policy

## Reporting a vulnerability

Email the maintainer (see `git log` author) with "scheduler security" in the subject. Do not open a
public issue. Expect an acknowledgement within 3 working days. Include the URL or command, the role
you were logged in as, and what you could read or change.

## Supported versions

Only the latest commit on `main` (pre-pilot; no tagged releases yet).

## What the app defends (and where it is tested)

| Area | Posture | Pinned by |
|---|---|---|
| Access gate | Login required on every page; unsafe methods need the `admin`/`hod` role. On by default (`DJANGO_DEBUG` defaults off). | `scheduler/test_security*.py`, deploy smoke asserts `/publish/` → 302 |
| Student records | Admin, same-department HOD, or the student themself; anything else gets 404. | `scheduler/test_student_authz.py` |
| AI endpoints | Session + CSRF + role gate; no `csrf_exempt`; no exception text to clients. | `ai/test_r1_honest_ai.py`, `ai/test_r1_error_envelope.py` |
| AI proposals | Approval records a decision only. The LLM never writes the timetable. | `ai/test_r1_honest_ai.py` |
| Provider keys (BYOK) | AES-256-GCM envelope under `SCHED_CREDENTIAL_KEY`; rotate with `manage.py rotate_credential_key`. | `scheduler/test_rotate_credential_key.py` |
| Outbound LLM calls | URL allow-list, redirects refused (`ai/netguard.py`). Known limit: DNS-rebinding TOCTOU. | `ai/test_netguard.py` |
| API tokens | Per-caller, sha256 at rest, scoped, revocable (`manage.py api_token`). | `scheduler/test_api_token*.py` |
| Audit log | Append-only via the ORM, hash-chained; `manage.py verify_audit` exits 2 and names a tampered row. Detects tampering, cannot prevent it. | `scheduler/test_audit_chain.py` |
| Backups | Owner-only (0600/0700), integrity-verified. Off-box copy is a human step (`BACKUP_REMOTE`). | `tests_e2e/test_backup_script.py` |

## Known gaps

See `docs/risk_log.md`. In short: no SIGTERM-during-publish drill yet, no off-box backup configured,
SQLite-only backups, and the legacy shared `SCHED_API_TOKEN` still exists with full scopes.
