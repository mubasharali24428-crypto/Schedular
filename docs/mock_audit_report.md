# MOCK-label disclaimer audit (P62 — closes Phase 6)

Locked rule: lab windows prefilled = MOCK ONLY, always labeled,
runtime-editable, never hardcoded times, never treated as official.
Method: file-text presence per surface (`tests_e2e/test_mock_disclaimers.py`;
`prompt_pack` imported read-only). No surface was fixed — FAILs go to owners.

## Per-surface verdict

| Surface | Where checked | Verdict | FAIL owner (lane + file) |
|---|---|---|---|
| UI sidebar badge | `templates/base.html` (`MOCK DATA`) | PASS | — |
| Window editor page | `templates/windows.html` (`MOCK — EDITABLE`) | PASS | — |
| Import preview | `templates/import.html` (MOCK-prefill note in the intro card) | PASS (P62 A0) | — |
| Export pages | `templates/export.html` (MOCK note under the header) | PASS (P62 A0) | — |
| Export bytes (CSV/ICS/PDF) | machine-clean BY DESIGN (P62 A0): frozen P55 shapes, comment lines would break parsers; humans covered by page note + docs; pinned by test | PASS by decision | — |
| Assistant prompts | `ai/prompts.py::prompt_pack` (every entry carries MOCK) | PASS | — |
| Docs posture (broad) | `docs/data_dictionary.md` ("MOCK: = prefill fixtures only … never treat as official") | PASS | — |
| P55 contract doc | `docs/integration_contract.md` (provenance note under NOT contracted) | PASS (P62 A0) | — |

## Follow-up

- All 8 assertions green; regen: `pytest tests_e2e/test_mock_disclaimers.py -q` + `python manage.py check`.
