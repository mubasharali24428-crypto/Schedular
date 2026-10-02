# P73 load test report — pilot scale (A5, 2026-10-01)

Environment: in-process Django test Client (no network/WSGI), SQLite dev DB,
macOS single box, no new deps. Data: seeded 3-dept pilot shape — CSE (draft +
published with solved snapshot) + MECH (draft) from `seed_mock`, ECE (draft)
added via ORM in the fixture. 300 mixed GETs, fixed mix, prod profile
(`SCHED_REQUIRE_LOGIN` on, `SCHED_API_TOKEN` set via `override_settings`).

## Measured (from `pytest tests_e2e/test_load_pilot.py -q -s`)

| route class | n | mean ms | p95 ms | max ms | status |
|---|---|---|---|---|---|
| /publish/ | 80 | 3.6 | 3.6 | 41.6 | 200 |
| /export/csv/ | 60 | 1.8 | 2.4 | 2.8 | 200 |
| /api/v1/versions | 60 | 0.5 | 0.7 | 1.1 | 200 |
| /my/ | 60 | 2.7 | 3.2 | 6.2 | 200 |
| /healthz/ | 40 | 0.6 | 0.7 | 1.6 | 200 |

Total wall: 0.61s for 300 requests (fixture migrate + seed + solve excluded).

## Gates
- No 500s: PASS — all 300 responses 200 (auth + token paths exercised).
- p95 < 500ms per route class: PASS (generous single-box target; observed p95 <= 3.6ms).
- Total suite wall < 60s: PASS (0.61s).

## Honest limit
In-process Client != production load: no network, no WSGI server, no concurrent
users, warm caches, single process. Absolute numbers will drop on a real box;
the gate that matters here is "no 500s at pilot scale". Real load waits for
staging on a box (P74+).
