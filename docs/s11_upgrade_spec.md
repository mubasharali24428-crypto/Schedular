# S11 Upgrade Spec — seeded generator, disruption repair, engine path

> **A0 unblock, 2026-09-30 — owner-approved S11 kickoff.** Work order for the upgrades in the
> keep/upgrade/merge plan. Decisions D1–D5 were **RATIFIED by the owner on 2026-09-30**; log any
> change here. Read with `docs/issue9_cp_sat_recommendation.md`
> (engine trigger), `docs/facescope_alignment.md` §5 (backlog), and AGENTS.md (ownership + rules).

Context: the pre-flight register (AGENTS.md handoff 2026-09-30, `docs/risk_log.md` item 7)
closed two blockers (ortools installed, git baseline) and left three design issues open.
This spec converts those into sessions with owners, files, and named verifies.

## 0. Decisions (RATIFIED by owner 2026-09-30)

| id | decision | why |
|----|----------|-----|
| D1 | Repair MVP = moves + cancel-with-note. **No substitute teacher** (needs `Assignment.substitute_teacher`, phase 2). | zero schema change; smallest correct step |
| D2 | A repair result is stored as a **new draft `TimetableVersion`**; publishing supersedes via archive. Published/archived rows are never mutated. | `_saved_assignments` + archived exports must stay exact |
| D3 | CP-SAT determinism policy: `num_search_workers=1`, fixed `random_seed`, explicit tie-break. Dual-run matrix before any flip; goldens regenerated only in the flip session. | goldens must stay byte-stable; ISSUE-9 already demands this |
| D4 | `requirements.txt` floor `ortools>=9.12,<10` (py3.13 wheel floor; installed 9.15.6755). | reproducible install on this interpreter |
| D5 | This spec is the work order; the baseline commit (`a33a841`) is the rollback point. Sessions end with a named verify + 5-line report. | CTO rules 3/5/8 |

What this spec deliberately does NOT include: substitute-teacher assignment, a
`DisruptionEvent` model (stateless v1 — the new version + `AuditLog` carry the record),
whole-week room closures, overlay-on-published repairs (rejected under D2), any RL/GA/ACO
machinery (research repo only), and unification of `CONFLICT_CODES`.

## 1. Workstream A — seeded instance & disruption generator (`solver/gen.py`, owner A2)

**Goal.** Deterministic, parametrized synthetic instances + disruption event payloads for
tests, load checks, and the future CP-SAT dual-run. **Non-goals:** no Django import, no new
libraries, never in the production solve path (test utility only), not a pilot data source.

**Interface (pure dicts; stdlib `random` only — no module-level randomness, no time):**

```python
SIZES = {  # size -> (departments, sessions, teachers, rooms) — the roadmap's small/medium/large
    "small":  (1, 20, 10, 5),
    "medium": (3, 100, 40, 25),
    "large":  (5, 300, 120, 80),
}

def instance(seed: int, size: str = "small") -> dict:
    """Frozen solver payload {sessions, rooms, change_requests: []}. Same seed -> identical dict."""

def disruption(seed: int, request: dict, kind: str) -> dict:
    """One deterministic event payload for plan_reschedule (kinds in §2.2)."""
```

**Generation rules (all deterministic):**
- `random.Random(seed)` only; ids `gen-s-<n>` / `gen-t-<n>` / `gen-r-<n>`; stable ordering.
- durations 60–180 on the 30-min grid; `combined_strength` 30–90; `is_merged` mostly `False`
  (domain: merge is opt-in), with a small merged subset whose capacity keeps them placeable.
- ~20% of rooms are `lab`; lab rooms carry MOCK-labelled windows (`applies_to` prefixed
  `MOCK:gen-lab`); lab sessions get `required_room_type="lab"` + `windows_group="gen-lab"`
  so the S3/S4 rules are genuinely exercised. Never official-looking labels.
- every generated payload must pass `normalize_request` unchanged (test asserts no `ContractError`).
- load factor tuned so small/medium are fully placeable by the heuristic at the golden seeds
  (counts recorded in G3); large is intentionally dense — placement count recorded, not required complete.

**Sessions:**

| id | lane | files | content | named verify |
|----|------|-------|---------|--------------|
| G1 | A2 | `solver/gen.py`, `solver/test_s11_gen.py` | core: room/session builders + `instance()` + determinism & validity tests (same seed → same bytes; all sizes' counts exact) | `pytest solver/test_s11_gen.py solver/ -q` |
| G2 | A2 | `solver/gen.py`, `solver/test_s11_gen.py` | `disruption()` for §2.2 kinds + determinism tests (target exists in the request) + medium-instance solve smoke: zero hard violations among placed blocks | same as G1 |
| G3 | A5 | `tests_e2e/test_generated_matrix.py` | matrix: small/medium across 3 golden seeds through the solver; assert no hard violations; freeze placement counts as expectations (large behind an env flag) | `pytest tests_e2e/ -q` |

Notes: keep `gen.py` ≤ ~180 lines. If a session's diff breaks the <100-line rule, split G1
into G1a (builders) + G1b (sizes + public API) — A0 call at review. `solver/gen.py` is A2-owned
and stays ORM-free so both A2 and A5 test suites can consume it.

## 2. Workstream B — disruption repair ("teacher sick at 8AM", owner chain A2 → A1 → A3 → A5)

**Goal.** Admin-side disruption → minimal-change repair → preview (changed N of M + reasons)
→ apply → new draft version → normal publish. **Non-goals (v1):** no substitutes (D1); no
`DisruptionEvent` model (stateless: the new version + `AuditLog` carry the record); no
whole-week room closures; no overlay-on-published (D2); no RL.

### 2.1 Solver interface (additive; `solve()` untouched)

```python
# solver/reschedule.py (A2, pure dicts, no Django) — NEW module; repair.py stays change-request only
RESCHEDULE_CODES = (
    "disruption_unrepairable",   # no feasible minimal fix under the event's policy
    "no_alternative_room",       # room-based event: no alternative slot/room same-day
    "unplaced_session",          # reused verbatim: a block could not be placed
)

def plan_reschedule(request: dict, placements: list, events: list) -> dict:
    """Minimal-change repair of `placements` under `events`.

    Validation gate first (drift stops the line): normalize_request on the working
    request; placements must reference known sessions/rooms and sit on the grid.
    Returns {"assignments": [...], "changes": [...], "conflicts": [...],
             "stats": {"changed": int, "total": int}}.
    """
```

- `placements` rows = the solve() assignment shape: `{session_id, day, start, end, room_id, part_index?}`.
- `changes[]`: `{"session_id", "action": "moved"|"unplaced", "from": {...}|null, "to": {...}|null, "reason": str}`
  — one entry per touched block only; `stats.total` = placements considered; `changed` = entries;
  untouched blocks produce no rows.
- `extra_class` appends its session payload to the working request before placement.
- Reuses `solver.solver._State` + `can_place` (same lane; no behavior change in `solver.py`).
- Determinism: no randomness; stable sorts only; events processed in the order received
  (A1 sorts deterministically before calling).
- New codes live in `RESCHEDULE_CODES`; `CONFLICT_CODES` in `solver.py` is NOT extended in v1
  (frozen surface; unification is a later A0 call).

### 2.2 Event kinds (v1)

| kind | payload | v1 behavior |
|------|---------|-------------|
| `instructor_absent` | `{kind, teacher, day, allow_day_move: bool}` | teacher blocked the whole day. `allow_day_move=false` → `disruption_unrepairable` + guidance text (escalate or cancel); `true` → try other days (teacher/section/room rules still apply) |
| `room_unavailable` | `{kind, room, day}` | move that room's blocks that day to alternatives (same-day only) |
| `equipment_failure` | `{kind, room, day}` | same mechanic as `room_unavailable`; kept for honest admin-facing labels |
| `extra_class` | `{kind, session: <Session shape>}` | place only the new session; existing blocks move only if a clash forces it |

### 2.3 Sessions

| id | lane | files | content | named verify |
|----|------|-------|---------|--------------|
| R1 | A2 | `solver/reschedule.py`, `solver/test_s11_reschedule.py` | skeleton + validation gate + room-move repair (room type, window/group, capacity; ranked by soft delta then stable order) + determinism tests (placements built by running `solve()` on gen fixtures) | `pytest solver/test_s11_reschedule.py -q` |
| R2 | A2 | same files | `instructor_absent` (+`allow_day_move`), `extra_class`, `RESCHEDULE_CODES`, stats; unrepairable path tested | same as R1 |
| R3 | A1 | `scheduler/reschedule_api.py` (new); small refactor of `scheduler/assignments_api.py` | `preview(events)` / `apply(events)`; extract `store_assignments(version, rows)` from `solve_and_store` (identical behavior); apply = validate → repair → store under a **NEW draft** `TimetableVersion` → return (version, stats) | `pytest tests_e2e/ -q` + `python manage.py makemigrations --check` |
| R4 | A3 | `scheduler/views_ui.py`, `views_ui_urls.py`, `templates/reschedule.html` + partials | `/reschedule/` form → preview partial (KPI "changed N of M", from→to table, per-change reasons, conflicts) → apply (POST-only) → redirect to publish; `audit()` with actor+IP; nav link; page requires a published version | `pytest tests_e2e/ -q` |
| R5 | A5 | `tests_e2e/test_reschedule_flow.py` + docs | seeded published version → `room_unavailable` repair → new draft; published rows byte-identical after repair; change count matches expectation; supersede publish works; GET on apply → 405; login gate; runbook + ui_checklist updated | `pytest tests_e2e/ -q` |

Conventions: R4 copies the publish-page idioms (`MUTATING` POST-only guard, `audit()`, HTMX
partial/OOB patterns, `<body>` CSRF header). Migration check must stay clean in every app session.

## 3. Workstream E — engine path (DO NOT START until the ISSUE-9 trigger fires)

Trigger (quoted from `docs/issue9_cp_sat_recommendation.md`): a real department-week proven
**infeasible** by the heuristic where a feasible timetable exists **or** scope expands beyond
one department per grid **or** soft-cost complaints survive two consecutive pilot weeks.

| id | lane | content | named verify |
|----|------|---------|--------------|
| E0 | A2 (A0-executed unblock) | **choke point first**: `solver/engine.py::solve_current()` (env `SCHED_SOLVER_ENGINE=heuristic|cpsat`, default heuristic); both call sites switch to it (`assignments_api.solve_and_store`, `views_ui.export_csv` draft fallback) | full suite |
| E1 | A2 | `solver/cpsat_engine.py` skeleton: feasibility-only model (overlaps) behind the flag; `num_search_workers=1` + fixed seed (D3); nothing activated | `pytest solver/ -q` |
| E2 | A2 | full model: capacity + 10% merge buffer, room type, windows/groups, splits, merges; then run the existing `repair.apply_requests` after placement (same order as the heuristic) | `pytest solver/ -q` |
| E3 | A5 | dual-run matrix: both engines on all `solver/samples` + generated seeds; report zero-hard stability + soft-score delta (report only, no gate) | matrix report |
| E4 | A0 | flip decision + golden regeneration via `solver/samples.py` in one stamped session; never a silent engine change | full suite + `drift()` |

## 7. E4 verdict (P13, A0-stamped 2026-10-01) — NO-FLIP

Trigger unfired (no infeasible real week, no multi-dept scope, no 2-week soft
complaints) and E3 (`docs/dualrun_e3_report.md`) shows cpsat regressing soft
quality (gap term omitted) and placing 0/100 on medium under the 10s cap.
Decision: keep `heuristic` default; NO golden regeneration; `solve_current()`
default unchanged (verified). Revisit only when the ISSUE-9 trigger fires —
then re-run the E3 matrix first. Phase 0 (P01–P13) exits here; engine path
E0–E2 stays as flag-gated scaffolding.

## 4. Order, budget, session checks

- Order: **G1 → G2 → G3**; **R1 → R2 → R3 → R4 → R5** (R1 may start after G1 finishes; R5 last).
  E-series only after the trigger, separately approved.
- Budget: ~11 sessions total for A+B; each session: <100-line diff target, ONE named verify,
  5-line report (did / verify+output / next / risk / contract-drift).
- Per-lane chunks only — no cross-lane dependency inside a session (operating rule 2).

## 5. Named verifies (copy-paste)

```bash
cd /Users/user/scheduler
pytest tests_e2e/ solver/ ai/ -q            # any session (full suite)
pytest solver/ -q                           # solver sessions (G1-G2, R1-R2)
pytest tests_e2e/ -q                        # app sessions (G3, R3, R4, R5)
python manage.py makemigrations --check     # every app session
```

## 6. Pre-flight register → resolution map

| register item | status → where |
|---------------|----------------|
| ortools missing from env | **CLOSED** 2026-09-30 (installed; D4) |
| repo outside version control | **CLOSED** 2026-09-30 (baseline `a33a841`) |
| `solve()` has no placements channel | OPEN → §2.1 additive `plan_reschedule()` |
| published-row immutability vs repairs | OPEN → D2, enforced by R3–R5 |
| substitute teacher gap | DEFERRED → D1 phase 2 (`Assignment.substitute_teacher`, A1 migration) |
| soft weights pinned | DEFERRED → trigger-based upgrade (complaints ×2 weeks) |
| two `solve()` call sites | OPEN → E0 (before ANY engine work) |
| stochastic engine vs goldens | OPEN → D3 + E3/E4 |
| MOCK timings | OPEN (human action) → official timings before quality tuning |
| <100-line rule vs new modules | GUARDED → split notes in §1/§2 |

**Owner actions standing:** (1) collect official lab timings; (2) confirm or amend D1–D5;
(3) greenlight G1 when ready.


