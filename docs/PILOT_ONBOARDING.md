# Schedular pilot onboarding

**Audience:** department owner, scheduling administrator, teachers, ERP contact and deployment operator.

**Launch status:** P96 is blocked until the department owner signs the P95 gates.

## 1. Collect the pilot week

- The department owner selects one department and one representative week, identifies the administrator and ERP contact, and confirms official lab timings in writing.
- Prepare rooms and sessions CSVs and the matching manual timetable using the [pilot data request](pilot_data_request.md). Keep real department data in the approved handoff channel.
- Schedule administrator and teacher walkthroughs using the [P89 admin guide](admin_guide.md) and [P90 teacher quickstart](teacher_quickstart.md).

## 2. Rehearse on staging

From the repository root, run the [rehearsal script](../scripts/pilot_dry_run.sh). Use absolute paths for the real pilot files.

```sh
scripts/pilot_dry_run.sh
scripts/pilot_dry_run.sh /absolute/path/rooms.csv /absolute/path/sessions.csv
```

Save the room and session summaries. Both must report zero rejected rows. The default inputs are sample fixtures, and the script's shadow step is a module smoke check. For the real week, review warnings, follow the admin guide to import into staging, then compare the staged schedule with the manual timetable and review conflicts. Save the shadow report.

## 3. Walk through roles and recovery

- The administrator rehearses a draft, validation, departmental publish and snapshot export in staging.
- Teachers rehearse viewing the published timetable, submitting a change request and subscribing to ICS.
- The ERP contact rehearses a published-only read with the operator.
- The operator runs the [release checklist](release_checklist_v2.md) on staging and records a recovery drill within seven days of launch. Use the [rollback runbook](runbook.md#rollback) and the database-specific [DR procedure](dr_runbook.md#3-drill-procedure-quarterly).

## 4. Sign and launch

Attach the import logs, shadow report, staging results, training and ERP acknowledgements, and recovery record to [P95 go/no-go](go_nogo_v2.md). The owner records the decision. After a signed GO, publish the approved pilot week, notify the ERP contact and start [week-one monitoring](week1_monitoring.md).
