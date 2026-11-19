# Production-grade status

This maps the ten [roadmap exit checks](next_100_sessions.md#definition-of-production-grade-exit-checklist) to repository evidence and outstanding pilot work. **PROVEN IN CODE** includes local tests and synthetic rehearsals. **PROVEN LIVE** requires evidence from the real pilot.

| Roadmap exit check | Status | Evidence and remaining work |
| --- | --- | --- |
| Four consecutive weeks of zero-hard-violation publishes | BLOCKED HUMAN | [Department publish tests](../scheduler/test_department_publish.py) exercise shared-room clash prevention. Four weeks of official data and publish records are pending. |
| Live disruption repair and <10% room-event change rate | BLOCKED HUMAN | [Repair flow](../tests_e2e/test_reschedule_flow.py) exercises draft repair. Measure real room events after launch. |
| Teacher zero-edit and department scoping | PROVEN IN CODE | [Writer boundary](../tests_e2e/test_writer_role_at_the_view.py), [template/server alignment](../tests_e2e/test_security_alignment.py) and [department publish UI](../scheduler/test_department_publish_ui.py). |
| ERP reads the API and exports come from snapshots | BLOCKED HUMAN | [P49 contract](next_100_sessions.md#phase-5--erp--integrations-p49p55) and [export tests](../tests_e2e/test_s6_export.py). ERP contact and a real consumer read are pending. |
| Restore and rollback drills with stamped DR runbook | BLOCKED HUMAN | [Local drill log](dr_runbook.md#3a-drill-log) records scratch restore and rollback. The operator needs the pilot recovery record and off-box restore evidence. |
| Complete audit and running retention job | BLOCKED HUMAN | [Retention tests](../tests_e2e/test_audit_retention.py) and [operations runbook](runbook.md#operate). Validate mutation audit coverage and retain evidence of the scheduled job on the target host. |
| Pilot-scale load test and stamped capacity document | PROVEN IN CODE | [Capacity sizing](capacity_sizing.md#stamp) records synthetic pilot-scale checks and the A0 stamp. Target-host performance is pending. |
| Signed v2 security checklist and dependency audit | BLOCKED HUMAN | [Security checklist](security_checklist_v2.md) records enforcing tests and open operator work. Capture the current audit and owner sign-off. |
| Admin and teacher documentation shipped and training delivered | BLOCKED HUMAN | [Admin guide](admin_guide.md) and [teacher guide](teacher_quickstart.md) are available. Record attendance and distribution. |
| Signed P95 and live monitoring/triage | BLOCKED HUMAN | [P95](go_nogo_v2.md) is unsigned. [Week-one monitoring](week1_monitoring.md) starts at P96. |
