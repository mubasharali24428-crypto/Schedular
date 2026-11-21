"""A3 URL names — the `ui:` namespace every template already referred to.

Kept next to the views under A3's `views_ui*` filename prefix so the lane owns both
halves; `config/urls.py` includes this module at the site root.
"""
from django.urls import path

from scheduler import views_ui as views
from scheduler import views_student as student_views
from scheduler import views_advanced_ai as advanced_ai_views
from scheduler.views_ui_assistant import (assistant, assistant_availability_print,
                                          assistant_cancel, assistant_export,
                                          assistant_pin, assistant_stream,
                                          assistant_visual)

app_name = "ui"

urlpatterns = [
    path("assistant/", assistant, name="assistant"),
    path("assistant/stream/", assistant_stream, name="assistant_stream"),
    path("assistant/cancel/", assistant_cancel, name="assistant_cancel"),
    path("assistant/visual/<str:kind>/", assistant_visual, name="assistant_visual"),
    path("assistant/availability/print/", assistant_availability_print,
         name="assistant_availability_print"),
    path("assistant/pin/", assistant_pin, name="assistant_pin"),
    path("assistant/<int:pk>/export/", assistant_export, name="assistant_export"),
    path("assistant/<int:pk>/", assistant, name="assistant_thread"),
    path("settings/", views.settings_hub, name="settings"),
    path("settings/health/", views.system_health, name="settings_health"),
    path("settings/profile/", views.settings_profile, name="settings_profile"),
    path("settings/people/", views.settings_people, name="settings_people"),
    path("settings/people/<int:pk>/", views.settings_person_update, name="settings_person_update"),
    path("settings/people/new/", views.settings_person_create, name="settings_person_create"),
    path("settings/tokens/", views.settings_tokens, name="settings_tokens"),
    path("settings/feeds/", views.settings_feeds, name="settings_feeds"),
    path("settings/webhooks/", views.settings_webhooks, name="settings_webhooks"),
    path("", views.dashboard, name="dashboard"),
    path("sections/", views.sections, name="sections"),
    path("sections/<int:pk>/delete/", views.section_delete, name="section_delete"),
    path("sections/<str:code>/", views.section_timeline, name="section_timeline"),
    path("rooms/", views.rooms, name="rooms"),
    path("rooms/partial/", views.rooms_partial, name="rooms_partial"),
    path("rooms/<int:pk>/delete/", views.room_delete, name="room_delete"),
    path("rooms/<int:pk>/ics-revoke/", views.room_ics_revoke, name="room_ics_revoke"),
    path("sessions/", views.sessions, name="sessions"),
    path("sessions/partial/", views.sessions_partial, name="sessions_partial"),
    path("sessions/options/", views.session_options, name="session_options"),
    path("sessions/<int:pk>/delete/", views.session_delete, name="session_delete"),
    path("teachers/", views.teachers, name="teachers"),
    path("teachers/partial/", views.teachers_partial, name="teachers_partial"),
    path("windows/", views.windows, name="windows"),
    path("windows/<int:pk>/delete/", views.window_delete, name="window_delete"),
    path("requests/", views.requests_page, name="requests"),
    path("requests/new/", views.request_new, name="request_new"),
    path("requests/create/", views.request_create, name="request_create"),
    path("requests/bulk/", views.request_bulk_decide, name="requests_bulk"),
    path("requests/<int:pk>/approve/", views.request_decide, {"status": "approved"}, name="request_approve"),
    path("requests/<int:pk>/reject/", views.request_decide, {"status": "rejected"}, name="request_reject"),
    path("my/", views.my_timetable, name="my_timetable"),
    path("grid/", views.timetable_grid, name="timetable_grid"),
    path("schedule/", views.term_schedule, name="term_schedule"),
    path("schedule/export.csv", views.term_export_csv, name="term_export_csv"),
    path("schedule/export.ics", views.term_export_ics, name="term_export_ics"),
    # S8: in-app term editor — create/update terms; add/delete meetings, exceptions, events.
    path("schedule/edit/", views.term_editor, name="term_editor"),
    path("schedule/edit/term/save/", views.term_editor_save, name="term_edit_save"),
    path("schedule/edit/meeting/add/", views.meeting_add, name="meeting_add"),
    path("schedule/edit/meeting/<int:pk>/save/", views.meeting_update, name="meeting_update"),
    path("schedule/edit/meeting/<int:pk>/delete/", views.meeting_delete, name="meeting_delete"),
    path("schedule/edit/exception/add/", views.exception_add, name="exception_add"),
    path("schedule/edit/exception/<int:pk>/delete/", views.exception_delete, name="exception_delete"),
    path("schedule/edit/event/add/", views.event_add, name="event_add"),
    path("schedule/edit/event/<int:pk>/delete/", views.event_delete, name="event_delete"),
    path("schedule/<str:code>/edit/", views.term_editor, name="term_editor_term"),
    path("publish/", views.publish_page, name="publish_page"),
    path("publish/<int:pk>/", views.publish_version, name="publish"),
    path("publish/<int:pk>/archive/", views.archive_version, name="archive"),
    path("publish/<int:pk>/validate/", views.validate_draft_page, name="validate_draft"),
    path("publish/<int:pk>/scorecard/", views.publish_scorecard_view, name="publish_scorecard"),
    path("export/", views.export_page, name="export"),
    path("export/csv/", views.export_csv, name="export_csv"),
    path("export/csv/excel-safe/", views.export_csv_excel_safe, name="export_csv_excel_safe"),
    path("export/pdf/", views.export_pdf, name="export_pdf"),
    path("export/pdf/enhanced/", views.export_pdf_enhanced, name="export_pdf_enhanced"),
    path("export/pdf/download/", views.export_pdf_download, name="export_pdf_download"),
    path("export/csv/enhanced/", views.export_enhanced_csv, name="export_enhanced_csv"),
    path("export/ics/", views.export_ics, name="export_ics"),
    # P51: signed per-teacher subscription (sessionless; token is the auth).
    path("my/ics/<str:token>/", views.export_ics_subscribed, name="my_ics_subscribed"),
    path("reschedule/", views.reschedule_page, name="reschedule_page"),
    path("reschedule/preview/", views.reschedule_preview, name="reschedule_preview"),
    path("reschedule/apply/", views.reschedule_apply, name="reschedule_apply"),
    # Phase 3 scheduling power tools: skills matrix (3.1), availability prefs
    # (3.9), drag-drop draft editor with weights + scoped re-solve (3.3-3.6),
    # what-if compare (3.10), room feature tags (3.7).
    path("skills/", views.skills_page, name="skills_page"),
    path("skills/<str:teacher>/", views.teacher_skills, name="teacher_skills"),
    path("availability/", views.availability_page, name="availability_page"),
    path("drafts/<int:pk>/", views.draft_grid, name="draft_grid"),
    path("drafts/<int:pk>/move/", views.draft_move, name="draft_move"),
    path("drafts/<int:pk>/explain/", views.draft_explain, name="draft_explain"),
    path("drafts/<int:pk>/weights/", views.draft_weights, name="draft_weights"),
    path("drafts/<int:pk>/resolve/", views.draft_resolve, name="draft_resolve"),
    path("compare/", views.compare_page, name="compare_page"),
    path("rooms/<int:pk>/features/", views.room_features, name="room_features"),
    path("import/", views.import_page, name="import_page"),
    path("import/<str:kind>/preview/", views.import_preview, name="import_preview"),
    path("import/<str:kind>/apply/", views.import_apply, name="import_apply"),
    # Phase 4 data integrity: batch undo (4.3), column mapping (4.2), audit
    # viewer (4.7), ERP drift queue (4.4), room ICS subscription (4.6).
    path("import/batches/", views.import_batches, name="import_batches"),
    path("import/batches/<int:pk>/undo/", views.import_batch_undo, name="import_batch_undo"),
    path("import/mapping/", views.import_map_page, name="import_map_page"),
    path("import/mapping/columns/", views.import_map_columns, name="import_map_columns"),
    path("import/mapping/<str:kind>/preview/", views.import_map_preview, name="import_map_preview"),
    path("import/mapping/<str:kind>/template/", views.import_template_save, name="import_template_save"),
    path("import/mapping/templates/<int:pk>/delete/", views.import_template_delete, name="import_template_delete"),
    path("audit/", views.audit_page, name="audit_page"),
    path("erp-drift/", views.erp_drift_page, name="erp_drift_page"),
    path("erp-drift/<int:pk>/resolve/", views.erp_drift_resolve, name="erp_drift_resolve"),
    path("room/ics/<str:token>/", views.export_ics_room_subscribed, name="room_ics_subscribed"),
    # Phase 5: utilization + request analytics (5.4/5.5), captured errors
    # (5.3), shadow engine comparison (5.6).
    path("analytics/", views.analytics_page, name="analytics_page"),
    path("metrics/html/", views.metrics_page, name="metrics_page"),
    path("errors/", views.errors_page, name="errors_page"),
    path("shadow/", views.shadow_page, name="shadow_page"),
    # Phase 5.8: explicit student identity links.
    path("students/link/request/", student_views.student_link_request, name="student_link_request"),
    path("students/link/<int:pk>/decide/", student_views.student_link_decide, name="student_link_decide"),
    # Phase 6 surface: rollover (6.1), exams (6.2), bookings (6.3), blackouts
    # (6.4), swaps (6.5), student calendar (6.6), print cards (6.7), widget
    # feed (6.8).
    path("rollover/", views.rollover_page, name="rollover_page"),
    path("exams/", views.exams_page, name="exams_page"),
    path("bookings/", views.bookings_page, name="bookings_page"),
    path("blackouts/", views.blackouts_page, name="blackouts_page"),
    path("requests/swap/", views.swap_request_view, name="swap_request"),
    path("requests/<int:pk>/consent/", views.swap_consent_view, name="swap_consent"),
    path("students/<int:student_id>/calendar/", views.student_calendar, name="student_calendar"),
    path("print/card/", views.print_card, name="print_card"),
    path("widget/<str:token>.json", views.widget_feed, name="widget_feed"),
    path("disruptions/", views.disruptions_page, name="disruptions_page"),
    path("notifications/", views.notifications_page, name="notifications"),
    # Phase 2: the in-app inbox (2.1) and the per-request negotiation thread (2.4).
    path("inbox/", views.inbox, name="inbox"),
    path("requests/<int:pk>/", views.request_thread, name="request_thread"),
    path("setup/", views.setup_wizard, name="setup_wizard"),
    path("llm-keys/", views.llm_keys, name="llm_keys"),
    # Student ERP Integration (Phase 2)
    path("students/", student_views.student_list, name="student_list"),
    path("share/<str:token>/", student_views.student_public, name="student_public"),
    path("students/me/", student_views.student_timetable, name="student_own"),
    path("students/<int:student_id>/", student_views.student_timetable, name="student_timetable"),
    path("students/<int:student_id>/courses/", student_views.student_courses, name="student_courses"),
    path("students/<int:student_id>/share/", student_views.student_schedule_share, name="student_share"),
    # Advanced AI Scheduling (Phase 2)
    path("advanced-ai/", advanced_ai_views.advanced_ai_scheduling, name="advanced_ai_scheduling"),
]
