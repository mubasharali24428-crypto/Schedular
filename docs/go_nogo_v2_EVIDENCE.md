# Go / no-go v2 — evidence binder (code provable today)

> Maps each gate in `docs/go_nogo_v2.md` to **proof in repo** or **BLOCKED HUMAN**.
> This file does **not** sign the checklist — status remains **UNSIGNED** until a
> department owner signs with live evidence.

| Gate | Status | Proof (file / test) | Live gap |
|------|--------|---------------------|----------|
| **1. Real dept-week imported** | **BLOCKED HUMAN** | Dry-run path: `scripts/pilot_dry_run.sh`, `fixtures/pilot_rehearsal/`, `tests_e2e/test_pilot_dry_run_script.py`; doc samples: `tests_e2e/test_pilot_doc_pins.py` | OFFICIAL CSVs from department; written timing confirmation |
| **2. Shadow compare clean** | **PROVEN IN CODE** | `export/shadow.py::compare`; `tests_e2e/test_shadow_compare.py`; UI `scheduler/test_phase5_hardening.py::test_shadow_page_runs_comparison` | Manual sheet vs solved on **real** week |
| **3. Release gates green** | **PROVEN IN CODE** | `docs/release_checklist_v2.md`; `scripts/test_fast.sh`; CI workflow `.github/workflows/ci.yml` | Staging run of P88 on operator host |
| **4. Comms ready** | **BLOCKED HUMAN** | Docs: `docs/admin_guide.md` (P89), `docs/teacher_quickstart.md` (P90) | Training delivered; ERP contact notified |
| **5. Rollback proven** | **PROVEN IN CODE** | `scripts/rollback.sh`; `tests_e2e/test_rollback_drill.py`, `test_backup_drill.py`; `docs/runbook.md` | Drill **within 7 days of launch** on pilot host |

## Supporting gates (not in go_nogo_v2 table)

| Item | Status | Proof |
|------|--------|-------|
| Deploy preflight | **PROVEN IN CODE** | `scripts/deploy.sh --check`; `tests_e2e/test_deploy_scripts.py` |
| Merge readiness | **PROVEN IN CODE** | `docs/prompts/batch_runs/MERGE_PLAN.md` |
| Off-box backup | **BLOCKED HUMAN** | `docs/ops/BACKUP_REMOTE.template`; `docs/dr_runbook.md` §1 RPO caveat |

## Default decision

**NO-GO** for P96 until gates 1, 4, and live rows above are satisfied — unchanged from `docs/go_nogo_v2.md`.