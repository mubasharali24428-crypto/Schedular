# Pilot release candidate

**Suggested tag:** `pilot-v0.1-rc1`

**Candidate ref:** the verified `r0-secure-baseline` commit recorded in the [Batch 3 dual signoff](prompts/batch_runs/BATCH3_DUAL_SIGNOFF.md) and the [independent verify](prompts/batch_runs/BATCH3_VERIFY_OPUS.md).

## Changelog slice

- Batch 1 added writer metrics, signed student timetable sharing, in-place recurring meeting edit and an Excel-safe CSV companion.
- Batch 2 prepared the merge plan, deploy preflight, import dry-run, backup template and P95 evidence binder.
- Batch 3 improves dark-mode destructive-action hover contrast and adds [onboarding](PILOT_ONBOARDING.md), [production evidence status](PRODUCTION_GRADE_STATUS.md) and the [W31 decision](adr/ADR-W31-allocation.md).

See the [full changelog](../CHANGELOG.md) for earlier work and behavior details.

## Known limits

- Official department CSVs and lab timings, a named ERP contact, off-box backup setup and signed P95 are pending. P96 remains blocked.
- Real ERP consumption, staging evidence on the target host and the pilot monitoring window are pending.
- W31 remains experimental. The timetable heuristic remains the default and the CP-SAT flip is ISSUE-9 gated.

## Tag preparation

After [dual verification](prompts/batch_runs/BATCH3_DUAL_SIGNOFF.md) passes and the owner chooses the release commit, confirm that the tag name is available and use the verified SHA in place of `<verified-sha>`.

```sh
git tag -a pilot-v0.1-rc1 <verified-sha> -m "Schedular pilot release candidate 1"
```

The tag is proposed. Publishing it requires owner approval.
