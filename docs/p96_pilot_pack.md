# P96 pilot pack — the one-page ask

Everything the department owes the pilot, on one page. Each item names the document
to fill or sign; the formats are frozen and the importers are the acceptance test
(`scripts/pilot_dry_run.sh`).

## 1. Decide (department head)

- [ ] Pilot department + semester — one department only (the ISSUE-9 scope
      non-trigger; multi-campus is vetoed).
- [ ] Name the pilot owner who signs the go/no-go: `docs/go_nogo_v2.md`
      (five evidence-linked gates; unsigned stays NO-GO by design).

## 2. Provide (department office)

- [ ] `rooms.csv` — headers byte-exact per `docs/pilot_data_request.md` §2, with
      OFFICIAL lab timings confirmed in writing (replaces every MOCK: window).
- [ ] `sessions.csv` — same doc §2 (the courses for the pilot week).

## 3. Provide (ERP admin)

- [ ] A named ERP contact + integration intent: pull `/api/*`, receive the publish
      webhook, both, or neither — decide with `docs/secrets.md` §1.
- [ ] An off-box backup target: fill `docs/ops/BACKUP_REMOTE.template` into the
      deploy `.env` as `BACKUP_REMOTE`.

## 4. What happens once received (our side)

1. One command, CSVs to a reviewable draft: `manage.py onboard_department --dir
   <csv-folder> --department <dept>` (strict dry-run first; `--apply --semester <term>`
   imports, solves, lints, scorecards, and prints the human-inputs checklist). Any
   rejection stops the line before a single write — fix the CSVs, re-run.
2. Deploy preflight: `scripts/deploy.sh --check` on the target host (needs
   `APP_RESTART_CMD` from the host config — currently the one blocking input).
3. `manage.py rehearse_week --department <dept>`, then the real week-1 publish with
   monitoring per `docs/week1_monitoring.md`. From then on `manage.py autopilot_week`
   (cron-able) mints the weekly draft with lint + scorecard + HOD notification, and
   `manage.py quality_trend --department <dept>` guards the quality trend.
4. P95 go/no-go signed in `docs/go_nogo_v2.md` — launch.

A NO-GO by default is the safe posture: the system waits for a pilot, the pilot
never waits for the system.
