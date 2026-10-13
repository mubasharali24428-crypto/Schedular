# ADR 0004 — BYOK provider keys are envelope-encrypted

Status: accepted (dependency declared 2026-10-13, audit R0.3). Context: `scheduler/crypto.py`, `docs/secrets.md`.

Decision: provider keys are stored as `v1:<kdf>-<aead>:...` AEAD envelopes under `SCHED_CREDENTIAL_KEY`.
There is no stdlib AEAD, so `cryptography` (AES-256-GCM) is a declared runtime dependency; PyNaCl is an undeclared optional alternative. No home-made cipher fallback: a missing key
or library fails closed with the fix in the message. Rotation: `manage.py rotate_credential_key`
(atomic, idempotent). Consequences: a ~43 ms scrypt per decrypt; losing the master key loses the keys.
