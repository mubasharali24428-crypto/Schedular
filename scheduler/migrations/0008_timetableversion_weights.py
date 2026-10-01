# P26 — nullable weights profile on TimetableVersion (no backfill: null = default).

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('scheduler', '0007_session_erp_id'),
    ]

    operations = [
        migrations.AddField(
            model_name='timetableversion',
            name='weights',
            field=models.JSONField(blank=True, default=None, help_text='Optional soft-weight profile, e.g. {"home_strength": 1.0}; null = pinned default.', null=True),
        ),
    ]
