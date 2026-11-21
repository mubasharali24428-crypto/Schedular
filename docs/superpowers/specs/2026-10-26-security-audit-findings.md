# Security audit — 2026-10-26 (backend + frontend)

Scope: every write path, export surface and department gate in `scheduler/`, `export/`,
`ai/` and `solver/`, read against the real dataset (306 sessions / 43 rooms / 24 teachers)
rather than the 20-row fixtures. Method: the `security-scan` skill's L2 and L3 local
reviews, then a manual read of the authorization rules (`role_of`, `department_scope`,
`visible_sessions`, `can_view_department`) and every place they are *not* applied.

Not covered: the cloud scan. `qodersec scan` refuses without `QODER_SDK_ACCESS_TOKEN`,
which this session does not have; no "clean cloud scan" claim is made anywhere.

## Fixed (each pinned by a test)

| # | defect | evidence | fix | test |
|---|--------|----------|-----|------|
| H-1 | **Stored XSS → HTML injection in the enhanced export.** `session_id` was interpolated into `<td>` unescaped while every neighbour field was escaped. `validate_session` accepted any non-empty code, so an imported/API-created session code of `<svg onload=…>` executed in the actor's browser when the enhanced export was opened (PDF/HTML is served `text/html`) | `export/enhanced.py:232`; `scheduler/rules_api.py::validate_session` had no code rule | the cell is escaped, **and** codes are constrained at every write: `rules_api._CODE` / `import_sessions._CODE_RE` = `^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$` (the rule `import_rooms` already applied to rooms) | `tests_e2e/test_enhanced_export_escaping.py` (feeds `<svg onload=alert(1)>` through the real exporter) |
| H-2 | **Cross-department writes.** The read side was department-scoped; `publish_version`, `archive_version`, `delete_session`, `delete_section`, `delete_room`, `delete_room_window`, `set_room_features` took only a pk. A CSE HOD could publish, archive, or delete a MECH row by guessing the id | `scheduler/services.py` — those seven functions | `_require_dept_scope(user, row)` inside each service (resolves `department` / Session's `dept` / Room's `home_dept`), refusing with `NotFound` so a hidden row looks missing (404), like every read gate; views pass `user=` | `tests_e2e/test_cross_department_writes.py` — 7 refusals + positive controls for the caller's own department |
| H-3 | **Unscoped repair read/write.** `preview()` / `apply()` used `published_version()` with no department, i.e. whichever faculty published last. A CSE HOD planned against — and `apply` minted a draft from — a MECH snapshot; the `/reschedule/` header named that foreign term too | `scheduler/reschedule_api.py`, `views_ui.reschedule_*`, `_reschedule_context` | `department=` threaded through preview/apply/`apply_reschedule`; the page header and teacher list resolve through the caller's scope; an unresolvable department is refused (403) instead of planning against an arbitrary snapshot | `tests_e2e/test_reschedule_ui.py` (unmapped caller 403 on preview **and** apply, no draft created; a later MECH publication does not retitle a CSE HOD's form) |
| M-2 | **Webhook egress followed redirects.** Endpoint URLs are validated (https, public host, 443) when saved, but `urllib.request.urlopen` follows 301/302/307 — so a permitted receiver could bounce the signed POST to `http://127.0.0.1:8000/admin/` after validation had passed: the classic redirect-SSRF bypass | `scheduler/webhooks.py::post_event` | `_NoRedirect` handler + module `_OPENER` (the same pattern `ai/providers.py` already uses), so a redirect response ends the delivery and is recorded as a failed, retryable outbox row | `scheduler/test_webhooks.py` (redirect refused; the default opener carries no redirect follower) |
| L-1 | `/skills/<teacher>/` filtered the teacher *list* by `power_teacher_names` but took the fragment's teacher straight from the URL, so any caller could read another department's qualifications by typing a name | `views_ui.teacher_skills` | same visibility predicate as the list; unknown/foreign name → 404 | covered by the skills-page pins; no new file |
| L-4 | **`ALLOW_PRIVATE_LLM_BASE_URL` was inert.** `services.checked_base_url` honoured it at save time, `ai/providers._request` did not — so a URL the operator was allowed to save was refused on the first call and the documented opt-in never worked | `ai/providers.py` + `scheduler/apps.py` | `is_loopback_url()` moved to `ai/netguard.py` (one implementation, aliased in services); `apps.ready()` injects a settings-backed policy into the client, which allows a **literal** loopback URL only when the setting is on. `ai/` stays Django-free (the import-boundary test enforces it). RFC1918 / link-local / metadata stay refused either way | `ai/test_providers.py::test_private_flag_makes_the_loopback_opt_in_real` |
| L-7 | **Teachers could not file a request in production.** `SecurityMiddleware` 403s every POST outside its allow-list, and `ui:request_create` was not on it — so the one write a teacher IS allowed to make was blocked. The view already pins the row to the caller's own name (`services.resolve_request_teacher`), so the entry was the missing half | `scheduler/security.py` allow-list | `ui:request_create` added, with the self-only rule noted at the entry | `scheduler/test_feedback_ui.py::test_teacher_reaches_the_flag_form_through_the_login_gate` |

Two gates were also made honest while fixing the above: `publish_version` and the other
five services gain an optional `user=` (CLI paths pass `None` and keep their old behaviour),
and the reschedule views now pass the caller's scope instead of the global one.

## Fixed in the second pass (the mediums and lows)

| # | defect | fix | test |
|---|--------|-----|------|
| M-1 | `/rooms/` built a room ICS URL for every reader, so any signed-in user received a 365-day, non-revocable bearer token for every room's timetable | the token is only rendered for a caller who may write; everyone else sees the room row without it | `tests_e2e/test_room_ics_token_visibility.py` |
| M-3 | a GET on `/export/csv/` (and `/enhanced/`) re-solved the whole database when nothing was published — a compute button for every signed-in reader | the draft fallback is a writer's preview; other roles read published snapshots (D2) and get the honest "nothing published" note. The department-scoping pins were re-pointed at a department HOD, so "own sessions only" is still asserted | `scheduler/test_phase1_remaining.py::test_draft_solve_is_a_writer_tool` |
| M-4 | `/schedule/` rendered one row per occurrence for the whole term, uncapped | 100/page through the shared pager; the heading still reports the full count | `tests_e2e/test_term_schedule_ui.py` |
| M-5 | `/audit/` was readable by every write role and re-hashed the whole log on each view | admin-only (the log spans every department), and past `AUDIT_CHAIN_VERIFY_MAX_ROWS = 200_000` the badge says "chain not checked" and names `manage.py verify_audit` instead of implying a clean chain | `scheduler/test_phase4_integrity.py::test_audit_page_is_admin_only_and_says_when_it_skips_the_chain` |
| L-3 | enhanced-CSV `course`/`teacher` were free text; a leading `=`/`+`/`-`/`@` becomes a formula in Excel | `_csv_safe()` prefixes those values in the human-facing enhanced CSV. `export/build.py` bytes stay frozen (P55/P62) | `export/test_enhanced.py::test_csv_neutralises_formula_prefixes_in_free_text` |
| L-5 | `seed_mock`, `seed_department`, `seed_faculty_rooms` wrote MOCK rows to any DB they were pointed at | shared `_seed_guard.require_seedable()`: refuses when DEBUG is off unless `--allow-production`; a test/in-memory database is always allowed, so the suite is unaffected | `scheduler/test_seed_guard.py` |
| L-6 | behind a proxy the throttle, access log and lockout share one bucket | not a code change — `X-Forwarded-For` is already trusted only from `SCHED_TRUSTED_PROXIES`. Documented as a required deployment setting with the failure mode spelled out (`docs/secrets.md`) | — |
| L-8 | `ToolUsageLog` grew with every assistant call and was never pruned | `manage.py prune_tool_usage --days N [--confirm]` (dry-run default, `--days` mandatory), mirroring `prune_conversations` | `scheduler/test_prune_tool_usage.py` |
| L-9 | an unexpected exception's text was rendered into the draft-grid fragment | a curated `ContractError`/domain message is still shown; anything else becomes "the solve failed — the error was recorded for the administrator" and the detail goes to the audit log | covered by the draft-grid tests |
| L-10 | the "shareable link" page promised "anyone with this link can view" but linked to the login-gated page | the page now says what the link does (in-app, signed-in, permission-checked). A truly public share page would be a new unauthenticated surface — an A0 decision | — |

## Fixed in the third pass — found by RUNNING the project, not reading it

The first two passes were code review. This one was `seed -> import -> publish -> API ->
exports -> pages -> roles` against a throwaway database built from the NUST dataset
(`/tmp/e2e_nust.py`, `/tmp/e2e_roles.py`, `/tmp/e2e_write_matrix.py`, throwaway scripts),
with `SCHED_REQUIRE_LOGIN` off — i.e. the dev posture the app actually runs in locally.
It found a class the review had asserted away, twice.

| # | defect | evidence | fix | test |
|---|--------|----------|-----|------|
| H-4 | **A teacher could publish a timetable.** `SecurityMiddleware` is the only place the write role was checked, and it is inert when `SCHED_REQUIRE_LOGIN` is off — so every mutating view depended on a deployment flag. Live: `POST /publish/<draft>/` returned **204** and the draft became the published snapshot | `views_ui.publish_version` (no view-level gate) + `middleware` allow-list semantics | `@require_write_role(refusal="html")` on the ten timetable writes (publish/archive/reschedule preview+apply/6 term-editor writes), with GET/HEAD/OPTIONS passed through so the pinned 405-on-GET contracts still hold, and an `authz_denied` audit row on every refusal | `tests_e2e/test_writer_role_at_the_view.py` — 403 + state unchanged for each route, writer positive control (204), refusal is audited |
| H-5 | **A teacher could edit the reference data of their own department**: create a room, a section, a window, a session; delete any of those four; rename a Term and move its dates (which shifts every dated occurrence). `role_of` was never consulted in those views — they only used `_can_write(request)` to decide **whether to render a Delete button** | live probe, before the fix: `POST /rooms/` → 200, row created; `POST /rooms/<own-dept pk>/delete/` → 200, row gone; `POST /schedule/edit/term/save/` (by pk) → term renamed and re-dated | `@require_write_role(refusal="html")` on `sessions`, `rooms`, `sections`, `windows` (the add forms post to the page view), the four `*_delete` views and `term_editor_save` | same file: those nine routes added to the parametrised refusal test, which now also asserts the row counts are unchanged |

**Why the suite stayed green through both.** The guard-scan test that was supposed to
prevent exactly this counted *any* occurrence of `_can_write` inside the function as a
guard, and held a hand-written list of view names. `_can_write(request)` in a delete view
is the template's button flag, not a refusal — and the list omitted four add forms and
four deletes. So the pin was fixed as well as the code:

- the list is now **derived from the URLconf**, not typed by hand (`urlpatterns` → each
  view's own module, so `views_ui_assistant.py` is in scope too);
- a guard must be a **refusal**: the `require_write_role` decorator, or a
  `_forbidden_response` that runs *before* the first write (`services.create_/update_/
  delete_/publish/apply_/set_/save_/…`, `.save(`, `.delete(`, `.update(`);
- the three views that are legitimately not writer-gated are in an allow-list whose
  entries each carry the name of the behavioural test that proves the refusal, and the
  scan fails if that function does not exist: `inbox` (mark-read, always filtered on
  `user=request.user`), `setup_wizard` (only while no superuser exists, and it spends a
  one-time token), `settings_person_create/update` (the service takes `actor` and refuses
  non-superusers) — each pinned live as well (`302`, no row created, role unchanged).

The read side was already correct: walking every page of `/sessions/` as a CSE teacher
rendered all 18 of the department's sections and **zero** ECE sections, and `/audit/`,
`/settings/people/` stay 403 for a teacher while `/my/` and filing a request still work.
Positive control after gating: the same admin add/delete round-trip on all four entities
returns 200 and the rows really change, so no legitimate write was collaterally closed.

The dataset defect this run also exposed (36 lab sessions unplaceable because labs were
sized for a whole section rather than a batch) is recorded in `docs/nust_fall2026_dataset.md`.

### The end-to-end run, in full

On a fresh throwaway DB (`/tmp/e2e-nust.sqlite3`, deleted and rebuilt by the script):

| step | result |
|------|--------|
| `seed_nust_fall2026` | 43 rooms / 306 sessions / 27 sections / 24 teachers (CSE 218, ECE 88) |
| `import_rooms` / `import_sessions`, dry-run then `--confirm` | 43 ok, 0 rejected / 306 written, 0 rejected |
| publish (one solve) | 305 placed, 1 conflict, ~13 s, 305 stored assignment rows |
| `/api/v2/versions` | 200 `{count, items}`, 1 version; assignments paged 100/100/100/5 → **305 of 305 readable**; `page_size` above the cap clamps, not errors; token revoked after use |
| exports from the published snapshot | CSV 16,542 B / 305 rows; ICS 63,835 B / 305 events / 305 `RRULE:FREQ=WEEKLY`; print PDF 30,304 B; enhanced CSV 16,665 B; enhanced PDF 77,622 B |
| independent overlap scan (re-reads the stored rows, not the solver's word) | 0 room, 0 teacher, 0 section double-bookings; 35 of 43 rooms used |
| 20 admin pages | all 200, 5–127 ms; largest dashboard 227 KB, `/grid/` 180 KB, `/skills/` 52 KB |
| teacher role posture | 403 on publish / reschedule apply / term meeting add / `/audit/` / `/settings/people/`; 200 on `/my/`; request filing still works (302) |

## Open — owner decisions only

- **M-1 residual — CLOSED 2026-10-30:** the token was a 365-day credential with no
  revocation list, and rotation meant changing `SECRET_KEY`, which logs everyone out.
  `scheduler/models_feed.py` adds `FeedRevocation` (sha256 of the token only, `unique`,
  attributable, never deleted) and `is_revoked` is enforced inside `ics_tokens.teacher_from`,
  `ics_tokens.room_from` and `widget_tokens.feed_for` — the only three ways a feed token
  resolves, so no consumer can forget it. Operators cut a link at `/settings/feeds/` (paste
  the leaked URL or the bare token) or beside the link in `/rooms/`; each cutoff audits
  `feed_revoked`. Cutoffs are per-token, not per-subject, because `TimestampSigner` stamps to
  the second: the room's next mint works, and a same-second re-mint is the same string and
  stays blocked. Tests: `scheduler/test_feed_revocation.py`, `tests_e2e/test_feed_revocation_ui.py`.
- **L-10 residual:** a truly sessionless student page (the widget JSON feed is the only
  sessionless surface today).
- **L-3 residual:** machine consumers of the enhanced CSV see the `'` prefix on a
  pathological value. A "safe for Excel" companion download would keep both clean.

## Deliberately untouched

Solver and engine choice (heuristic default; ISSUE-9 trigger unfired), the frozen contracts,
`export/build.py` machine bytes, and the human-gated pilot items (real department data,
official timings, host `.env`, ERP target). Models and migrations stayed untouched until the
M-1 residual above was closed — that one required a table (`0033_feedrevocation`), and nothing
else did.
