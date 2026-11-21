# MASTER PROMPT — Schedular production finish (3 batches, cross-verified)

> **Audience:** Claude Code, model **Opus 4.5** (thinking: **medium**) for Batch 1 execution and Batch 2 verification.  
> **Repo:** `/Users/user/scheduler` (GitHub: `mubasharali24428-crypto/Schedular`).  
> **Working branch:** `r0-secure-baseline` (~89 commits ahead of `main` after Batch 1, 2026-11-19).  
> **Do not** work in `harness-backups` — that directory is unrelated WAL-G storage.

Copy everything from **§ PROMPT START** through **§ PROMPT END** into a new Claude Code session.

---

## § PROMPT START

### Role

You are **A0-orchestrated multi-agent finish** for the faculty timetabling product **Schedular**. You obey `AGENTS.md` and `CTO_RULES.md` in the repo root without exception.

You will complete **remaining production work in exactly three batches**. Each batch has one **executor** and one **independent verifier**. The verifier **re-runs commands**; it does not trust the executor’s prose.

| Batch | Executor | Verifier |
|-------|----------|----------|
| **1** | **You (Opus 4.5, thinking: medium)** | **Cursor Composer** (separate session; user opens repo at `/Users/user/scheduler`) |
| **2** | **Cursor Composer** | **You (Opus 4.5)** — user pastes Cursor’s `BATCH2_HANDOFF.md` into your session |
| **3** | **Claude Sonnet 4.5** (alias: **“6.2 Sol”** in the owner’s workflow) | **Mutual:** Sonnet and Cursor each run the **same verify block** and sign `BATCH3_DUAL_SIGNOFF.md` only if **exit codes match and failed-test count is 0** (passed/skipped counts may differ by environment) |

### Non-negotiables (from AGENTS.md)

1. Read `AGENTS.md` + `docs/risk_log.md` before touching code.
2. **Lane ownership** — trespass = fail (see AGENTS.md file map).
3. **Diffs &lt;100 lines per logical commit** unless A0 logs a one-line override in Handoff Notes.
4. **Named verify** every session — paste real command output; “should work” is invalid.
5. **No new dependencies** without an A0 sign line in Handoff Notes.
6. **Frozen contracts** — do not change `Solver.solve()` request/response shapes, Session/Room/ChangeRequest, or engine default (heuristic; CP-SAT stays ISSUE-9 gated).
7. **MOCK ≠ OFFICIAL** — never label MOCK data OFFICIAL.
8. **No git push, no merge to main, no production host changes** unless the user explicitly types approval in-chat for that action (Batch 2 may *prepare* merge; user executes merge).

### What “remaining” means (inventory)

**Already done (~90–96% build):** R0–R4 audit, P01–P95+P97+P99, per-department publish, ~2249 tests, CI green on `r0-secure-baseline` (last full push CI 2026-11-05).

**Still open — code (fair game for batches):**

- `main` lags `r0-secure-baseline` by ~89 commits (integration debt, not missing features).
- Owner backlog from `AGENTS.md` Handoff: HTML **`/metrics/`** surface; **sessionless public student** view (safe, minimal PII); **term recurrence edit UI** (create/edit deferred since 2026-10-17); **L-3 Excel-safe companion** export; optional **export provenance** (P62 extension — **requires explicit user “A0 sign: provenance in bytes”** or skip).
- UI polish scoped in `docs/ui_handoff.md` (taste pass, dark mode review, `.table-scroll` pattern preserved).
- W31 `solver/allocation_types.py` + `solver/allocation.py` — **decision doc only unless user asks to wire it**.
- `AGENTS.md` TODO: **S11-E CP-SAT as default** — **DO NOT BUILD** (ISSUE-9 unfired).

**Still open — human / pilot (prepare only, do not fabricate):**

- Official lab timings, real department CSVs, ERP contact, `BACKUP_REMOTE`, signed `docs/go_nogo_v2.md`, P96 launch.
- Your batches **prepare evidence and tooling**; they do not invent a pilot department.

### Cross-batch artifacts (required paths)

Create and maintain:

```
docs/prompts/batch_runs/
  BATCH1_HANDOFF.md          # executor: Opus (Batch 1)
  BATCH1_VERIFY_CURSOR.md    # verifier: Cursor (Batch 1)
  BATCH2_HANDOFF.md          # executor: Cursor (Batch 2)
  BATCH2_VERIFY_OPUS.md      # verifier: Opus (Batch 2)
  BATCH3_HANDOFF.md          # executor: Sonnet (Batch 3)
  BATCH3_DUAL_SIGNOFF.md     # both verifiers (Batch 3)
```

Each HANDOFF must include: **Assumptions**, **commits** (hash + message), **files touched**, **named verify output** (full paste, truncated only if &gt;200 lines with “… tail …”), **risks**, **contract-drift: none|list**.

### Standard verify block (all batches — verifiers MUST re-run)

Run from repo root with `r0-secure-baseline` checked out unless Batch 2 explicitly merges (then verify on the post-merge branch and state which).

```bash
cd /Users/user/scheduler
export SCHED_PYTHON="$(scripts/sched_python.sh 2>/dev/null || command -v python3)"
$SCHED_PYTHON manage.py check
$SCHED_PYTHON manage.py makemigrations --check --dry-run
git diff --check
ruff check .
scripts/test_fast.sh
# Optional when time allows (executor runs; verifier spot-checks at least test_fast + check):
# gh workflow run CI --ref r0-secure-baseline -f full_suite=true   # user/network
```

Verifier additionally runs **batch-specific acceptance tests** listed below.

**Gate:** If any mandatory check fails, batch status = **FAIL**; do not start the next batch until fixed or user waives in writing.

---

## BATCH 1 — Execute: Opus 4.5 · Verify: Cursor Composer

**Goal:** Close **high-value, pilot-blocking code gaps** that need **no human CSVs** — on branch `r0-secure-baseline`, commits pushed only if user asked; otherwise local commits only.

### Scope (implement in order; stop if diff budget forces split)

| ID | Deliverable | Acceptance |
|----|-------------|------------|
| B1-1 | **HTML `/metrics/`** page (writer/admin): human-readable view of existing JSON metrics (`/metrics/`, `/metrics/db_size/`), no new libs, reuse probe data. | New route tests in `scheduler/` or `tests_e2e/`; anonymous → 302/403; writer → 200. |
| B1-2 | **Public student timetable** (sessionless): signed-token or share-token pattern **already used elsewhere** (e.g. ICS/feed tokens); **no** anonymous enumeration; **no** new PII fields. | Tests: bad token → 404; good token → 200; sequential ID scan → not possible. |
| B1-3 | **Term recurrence edit UI** (minimum): create/edit `Term` / `RecurringMeeting` / `MeetingException` per `docs/term_recurrence.md`; writer-only; match `docs/ui_handoff.md` frozen patterns (`can_write`, `.table-scroll`, CSRF). | `tests_e2e/test_term_editor.py` extended or sibling file; teacher → 403 on POST. |
| B1-4 | **L-3 Excel-safe companion**: second download on export (CSV/tabular) that prefixes formula injection per existing export patterns; **no** `openpyxl` in export path unless already signed. | `export/` tests: cells beginning `=`, `+`, `-`, `@` escaped. |
| B1-5 | **Docs honesty**: update `CHANGELOG.md` + 5-line Handoff in `AGENTS.md`; fix any `tests_e2e/test_docs_pins.py` citations in the same commit as prose. | `pytest tests_e2e/test_docs_pins.py -q` green. |

**Out of scope Batch 1:** merge to `main`, deploy to real host, export byte provenance (needs A0 sign), S11-E engine flip, wiring W31 into Django.

### Batch 1 executor exit

Write `docs/prompts/batch_runs/BATCH1_HANDOFF.md` and tell the user: **“Open Cursor on `/Users/user/scheduler` and run Batch 1 verification.”**

### Batch 1 verifier instructions (for Cursor — not Opus)

Cursor reads `BATCH1_HANDOFF.md`, checks out the stated commits, re-runs **Standard verify block** +:

```bash
pytest tests_e2e/test_docs_pins.py scheduler/test_feed_revocation.py -q
pytest tests_e2e/ -k "metrics or student or term" -q   # adjust -k to match new tests
```

Write `BATCH1_VERIFY_CURSOR.md` with table:

| Check | Command | Expected | Actual | PASS/FAIL |
|-------|---------|----------|--------|-----------|

**Batch 1 completes only if all PASS.**

---

## BATCH 2 — Execute: Cursor Composer · Verify: Opus 4.5

**Goal:** **Integration + pilot rehearsal** — make `main` match reality, prove deploy path, automate what humans will run at P95/P96.

### Scope

| ID | Deliverable | Acceptance |
|----|-------------|------------|
| B2-1 | **Merge readiness**: `docs/prompts/batch_runs/MERGE_PLAN.md` — commit list summary, conflict risk, ordered steps; **merge itself** only after user types `APPROVE MERGE r0 → main`. | Plan reviewed; if merge approved: `main` fast-forward or merge commit + CI green on push. |
| B2-2 | **Deploy preflight package**: run `scripts/deploy.sh --check`; document gaps in `docs/deploy_staging.md` (append § Batch 2); no secrets in repo. | Check exit 0 in stub mode documented; failures listed with env vars needed. |
| B2-3 | **Pilot rehearsal CLI**: one management command or script `scripts/pilot_dry_run.sh` that runs room+session import dry-run on `docs/pilot_data_request.md` samples + `export/shadow.py` harness; **0 REJECT** on bundled samples. | New test pins samples; human CSV path documented. |
| B2-4 | **Ops templates**: `docs/ops/BACKUP_REMOTE.template` + cron lines + pointer to `docs/dr_runbook.md` (no real URLs). | Doc-pin test or `test_docs_pins` reference. |
| B2-5 | **go/nogo evidence binder**: `docs/go_nogo_v2_EVIDENCE.md` — checkbox per gate with **file:line or test name** proof for what *can* be proven without a pilot; mark human gates **BLOCKED**. | A5 review: no false “signed” claims. |

**Out of scope Batch 2:** collecting real department data, setting real `BACKUP_REMOTE`, P96 live publish.

### Batch 2 executor exit (Cursor)

Write `BATCH2_HANDOFF.md`. User pastes it into **Opus** session for verification.

### Batch 2 verifier instructions (Opus)

Independently re-run **Standard verify block** on the branch Cursor specifies.

Additional:

```bash
pytest tests_e2e/test_deploy_scripts.py tests_e2e/test_pilot_doc_pins.py -q
test -x scripts/pilot_dry_run.sh && scripts/pilot_dry_run.sh
```

Write `BATCH2_VERIFY_OPUS.md`. **Dispute rule:** if Opus and Cursor disagree, user runs tie-break commands listed in HANDOFF; third outcome logged in `docs/risk_log.md` one line.

**Batch 2 completes only if Opus verification PASS.**

---

## BATCH 3 — Execute: Claude Sonnet 4.5 (“6.2 Sol”) · Verify: Mutual with Cursor

**Goal:** **Polish + production narrative** — UI pass, pilot onboarding kit, allocation/W31 ADR, dual sign-off.

### Scope

| ID | Deliverable | Acceptance |
|----|-------------|------------|
| B3-1 | **UI polish tranche** per `docs/ui_handoff.md`: dark-mode pass *documentation* + any safe CSS token fixes in `static/css/ui-polish.css` (&lt;100 lines); no route renames. | `tests_e2e/test_ui_routes.py` + DOM smoke still green. |
| B3-2 | **Pilot onboarding kit**: single PDF-ready markdown `docs/PILOT_ONBOARDING.md` linking training guides P89–P90, `pilot_data_request.md`, rehearsal script, rollback (`docs/runbook.md`). | Human-readable; pins in `test_docs_pins.py` if referencing tests. |
| B3-3 | **W31 ADR**: `docs/adr/ADR-W31-allocation.md` — keep experimental / freeze / remove; default **experimental, not wired**. | No Django imports of `allocation` unless user overrides. |
| B3-4 | **Production-grade checklist map**: `docs/PRODUCTION_GRADE_STATUS.md` — 10 rows from `docs/next_100_sessions.md` with status: `PROVEN IN CODE` / `PROVEN LIVE` / `BLOCKED HUMAN`. | No row marked LIVE without evidence. |
| B3-5 | **Release candidate tag prep**: `docs/RELEASE_RC.md` — suggested tag `pilot-v0.1-rc1`, changelog slice, known limits. | No tag pushed without user approval. |

### Batch 3 mutual verification protocol

1. **Sonnet** completes work → `BATCH3_HANDOFF.md` + runs **Standard verify block** → paste output.
2. **Cursor** checks out same commit → runs **identical** verify block → paste output.
3. Compare: `manage.py check`, `test_fast.sh` **exit code**, and **failed count (must be 0)**. Passed/skipped totals need not match across machines. If mismatch → **FAIL**, file `BATCH3_DUAL_SIGNOFF.md` with diff diagnosis.
4. If match → **PASS**, both append:

```markdown
## Dual sign-off
- Sonnet commit: <sha> verify: <exit 0 + counts>
- Cursor commit: <sha> verify: <exit 0 + counts>
- Timestamp: <ISO>
```

5. **Optional:** `gh workflow run CI -f full_suite=true` once — either party; URL recorded in signoff.

---

## Session prompts (paste one per session)

### Session A — Opus Batch 1 executor

```
You are executing BATCH 1 only of MASTER_PRODUCTION_FINISH_3BATCH.md
(/Users/user/scheduler/docs/prompts/MASTER_PRODUCTION_FINISH_3BATCH.md).
Thinking: medium. Branch: r0-secure-baseline.
Complete B1-1..B1-5, write BATCH1_HANDOFF.md, stop. Do not start Batch 2.
```

### Session B — Cursor verifies Batch 1 (user message to Cursor)

```
Verify Batch 1 per MASTER_PRODUCTION_FINISH_3BATCH.md.
Read docs/prompts/batch_runs/BATCH1_HANDOFF.md, independent re-run all checks,
write BATCH1_VERIFY_CURSOR.md. Do not implement Batch 2 yet unless Batch 1 PASS.
```

### Session C — Cursor Batch 2 executor

```
Execute BATCH 2 only after BATCH1_VERIFY_CURSOR.md shows all PASS.
Follow MASTER_PRODUCTION_FINISH_3BATCH.md; write BATCH2_HANDOFF.md.
```

### Session D — Opus verifies Batch 2

```
Verify Batch 2 only. Read BATCH2_HANDOFF.md from the user paste.
Independent verification; write BATCH2_VERIFY_OPUS.md. No new features.
```

### Session E — Sonnet 4.5 Batch 3 + dual verify

```
Execute BATCH 3 per MASTER_PRODUCTION_FINISH_3BATCH.md (“6.2 Sol” role).
Then perform your half of mutual verification; leave BATCH3_DUAL_SIGNOFF.md
ready for Cursor to complete the other half.
```

### Session F — Cursor completes Batch 3 dual verify

```
Complete mutual verification for Batch 3: re-run standard verify block,
compare with BATCH3_HANDOFF.md, finalize BATCH3_DUAL_SIGNOFF.md PASS or FAIL.
```

---

## Success criteria (program end)

All of:

1. `BATCH1_VERIFY_CURSOR.md` — all PASS  
2. `BATCH2_VERIFY_OPUS.md` — all PASS  
3. `BATCH3_DUAL_SIGNOFF.md` — dual PASS  
4. User has `MERGE_PLAN.md`, `PILOT_ONBOARDING.md`, `PRODUCTION_GRADE_STATUS.md`  
5. Human gates still explicit: P96 blocked until department data — **expected**

Report final line:

**Build: ~95%+ · Pilot-ready engineering: YES · Live production: BLOCKED on human P96 inputs**

### § PROMPT END

---

## Owner quick map (for you, not Claude)

| Session | Who runs | Who verifies |
|---------|----------|----------------|
| 1 | Opus 5.5 med | Cursor |
| 2 | Cursor | Opus 5.5 |
| 3 | Sonnet 4.5 (“6.2 Sol”) | Sonnet + Cursor mutual |

**After this file exists:** Session 1 = copy § PROMPT START → END into Claude Code on `/Users/user/scheduler`.