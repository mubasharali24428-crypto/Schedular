# Scheduler analysis and UI/UX review — 25 October 2026

The working project is `/Users/user/scheduler`. The starting folder, `/Users/user/scheduler-backups`, contains a historical Git bundle and a roadmap, not the runnable application. This review used a separate copy of the current working tree, including its existing uncommitted feature work. It did not restore the old bundle over the project.

The product has a substantial scheduling core: Django/HTMX pages, persisted publication snapshots, solver-based repair previews, department visibility, dated recurrence, import review, notifications, exports, and PostgreSQL backup tooling. The principal UI problem was discoverability: a long flat navigation list and a chat form embedded in credential settings made the features difficult to find. The roadmap alone is not a reliable inventory of unfinished features; many earlier entries now have implementations.

## Changes implemented

| Gap | Result |
|---|---|
| More than 25 ungrouped navigation destinations | Navigation grouped into Overview, Resources, Timetable, Operations, and Settings; client-side page search with a no-results state. Existing role gates retained. |
| Assistant hidden inside AI-key management | Dedicated `/assistant/` workspace with a central welcome, prompt suggestions, rounded composer, reasoning option, and model/settings link. Inspired by DeepSeek's chat layout while retaining Scheduler's identity. |
| Conversation models disconnected from chat | Successful exchanges saved using existing Conversation/ConversationMessage tables; recent threads, owner-only retrieval, ordered transcript, and bounded prior-message context. No migration needed. |
| Unsafe expectations about AI access | Chat explicitly says it has no live timetable data or executable tools. It links to Reschedule for reviewed changes. No timetable mutation is attached to free-form model output. |
| Unclear chat failure behavior | Input length limits, per-user five-second send cooldown, busy state, retained text on provider failure, disabled send when no key exists, and POST/redirect/GET after success. |
| Mobile menu lacked keyboard closure and focus containment | Close button, Escape, focus trap, background inertness, focus restoration, accurate expanded state, breakpoint cleanup, and scroll locking. |
| Dashboard could expose another department's newest publication | Reused scoped snapshot reads, filtered session/section/request counts, and restricted capacity reporting. Tests cover foreign publications and accounts without a department. Rooms remain shared resources. |
| Capacity bars used room capacity as a percentage | Bars now show empty seats divided by capacity. Removed the internal roadmap number from the heading. |
| Dashboard depended on a second request for its initial session list | Initial rows rendered on the server; overview does not expose delete buttons targeting a missing editor element. |
| Advanced tool arguments were not collected | Generated labels now point to input IDs; argument keys are explicit; lists/dictionaries are parsed as JSON, integers as numbers, booleans as checkboxes, and choice fields as selects. |
| Advanced results were interpolated into innerHTML | Results now use a text node inside a preformatted element, preventing HTML in tool results from becoming markup. |
| Advanced UI relied on an undefined `.hidden` utility | Added the utility and prevented repeated execution while a request is pending. |
| Credential page had an unclosed wrapper | Closed the markup and added named links to the dedicated assistant and advanced tools. |

The presentation uses a pale sidebar, restrained blue accents, neutral surfaces, clearer type hierarchy, light/dark themes, responsive spacing, and reduced-motion support. Django, HTMX, and the existing model/provider interfaces remain in place. No application dependency was added.

## Remaining gaps, ordered by priority

### P1 — Legacy AI approval action cannot be dispatched correctly

`scheduler/views_ai.py`, `handle_tool_execution` selects the review handler when `action == "review_proposal"`; `review_proposal_handler` reads that same field and accepts only `"approve"` or `"reject"`. A request cannot satisfy both conditions. Existing direct-handler tests do not exercise this dispatcher path. Introduce a separate decision field, validate its schema, and test the complete authenticated HTTP request and proposal ownership. This legacy endpoint was not connected to the new advisory composer.

### P1 — Advanced-tool scope selectors are not enforced by the server

Both `scheduler/views_advanced_ai.py` and `scheduler/views_advanced_ai_api.py` read `user_context` and discard it. The interface presents department, semester, and scope selectors even though those selections do not constrain the dispatcher. A write-role gate alone does not establish a HOD's department boundary. Move scope derivation to a server-owned service, validate each referenced session/version, and test that a HOD cannot request another department's records. Do not describe the visible selectors as access control.

### P2 — Three chat paths have inconsistent policies

The new workspace persists successful exchanges and applies its own short cooldown. The older `/llm-keys/` ask action and `/ai/ai/` chat handler still implement separate provider calls, history behavior, input limits, and error handling. Consolidate these behind one conversation service, preserving existing client compatibility. Add an account budget and concurrency policy across all entry points; the new cooldown is not a shared spend quota.

### P2 — Advisory chat is not an agent harness

The new page is a working advisory conversation UI, not a tool-running agent loop. It has no live schedule attachments, streamed response, cancellation, tool-run timeline, or proposal approval controls. A next iteration should supply explicitly selected, department-scoped context, then connect validated tool proposals to existing review/apply flows. Keep the distinction visible rather than imply a model already inspected the timetable.

### P2 — Legacy tool execution uses invented fallback context

`scheduler/views_ai.py::execute_tool_handler` falls back to `Unknown` department and `Fall 2024` semester from attributes normally absent on Django User. Resolve the department from the existing identity/scope service and require an explicit version/semester where it matters. Test with the actual AppUser mapping.

### P2 — Constraint diagnostics are a placeholder

`solver/profile.py::get_constraint_analysis` returns empty dictionaries and never uses its solver-state argument. Timing profiles exist, but this function cannot substantiate per-constraint diagnostic claims. Instrument the real evaluators or mark the diagnostics unavailable; test with a known conflict and a known soft penalty.

### P2 — Frontend delivery depends on a remote CDN

`templates/base.html` loads HTMX from unpkg. A blocked network or CDN outage disables the application's asynchronous forms and grid behavior. Vendor the approved release into static assets and verify its provenance, then test a network-isolated page. The dashboard's initial list now renders without this dependency, but the rest of the application still relies on it.

### P3 — Local test setup differs from the quickstart

The README installs `requirements.txt`; full test collection needs pytest-asyncio, which is present in `requirements-lock.txt` but absent from the loose file. A clean quickstart environment initially failed strict marker validation. Document a pinned development/test installation path. Test-only tools were installed into the review's isolated environment to continue verification.

### P3 — Conversation lifecycle remains basic

The workspace displays the 30 most recent active threads and feeds the last 12 messages (at most 2,000 characters each) into a model call. It does not yet offer pagination/search across all history, archive/rename controls, retention settings, or a running conversation summary. Long-thread context is intentionally bounded; older detail may not reach the model.

## Validation and limits

- Django system checks and migration-drift check passed.
- Focused assistant, department-authorization, and Phase 3 scheduling suite: **95 passed** before the final advanced-tool repairs.
- New regressions cover login/write roles, foreign and archived thread access, CSRF, successful persistence, bounded context, provider failure, escaped output, invalid input, missing key/cooldown, and scoped dashboard data.
- Browser checks cover 360/768/1024/1440 widths, no page-level overflow, navigation search, starter prompts, saved theme, mobile menu focus/Escape behavior, and JavaScript errors.
- Full suite and final browser results are recorded in `verification.md` alongside this report.
- Provider calls were mocked in tests. No paid model call or production deployment was performed. Existing uncommitted project work was preserved. SQLite verification does not replace the project's PostgreSQL concurrency and restore drills.

Reference: [DeepSeek's official chat](https://chat.deepseek.com/) and [official description of the DeepThink interaction](https://api-docs.deepseek.com/news/news250821/). Visual direction is inspired by the chat pattern, not a pixel-for-pixel clone.
