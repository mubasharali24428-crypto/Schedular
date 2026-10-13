# Wave 0 fix #16 — Session.dept (the solver's soft home-department
# preference was inert: assignments_api never emitted "dept", so
# solver.soft.home_cost always returned 0).
#
# Backfill rule (mirrors models_dept.sessions_for's Python-side full
# scan + set intersection — section_ids is a JSON list, so one pass in
# code order beats a backend-specific JSON query): a session's owning
# department is the single department its KNOWN sections agree on.
# Unanimous known sections resolve the dept; sessions whose sections
# span several departments, or name no known section, stay NULL rather
# than guessing (the solver treats null as "no home preference").
from django.db import migrations, models


def backfill_session_dept(apps, schema_editor):
    Session = apps.get_model("scheduler", "Session")
    Section = apps.get_model("scheduler", "Section")
    dept_by_code = dict(Section.objects.values_list("code", "department"))
    for session in Session.objects.order_by("code"):
        depts = {dept_by_code[code] for code in (session.section_ids or []) if code in dept_by_code}
        if len(depts) == 1:
            session.dept = depts.pop()
            session.save(update_fields=["dept"])


def clear_session_dept(apps, schema_editor):
    apps.get_model("scheduler", "Session").objects.update(dept=None)


class Migration(migrations.Migration):

    dependencies = [
        ("scheduler", "0013_llmcredential"),
    ]

    operations = [
        migrations.AddField(
            model_name="session",
            name="dept",
            field=models.CharField(blank=True, max_length=32, null=True),
        ),
        migrations.RunPython(backfill_session_dept, clear_session_dept),
    ]
