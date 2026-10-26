"""Phase 6 surface: ExamSitting + Blackout (new), ChangeRequest swap columns,
TermEvent booking kind."""
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("scheduler", "0031_phase5_hardening"),
    ]

    operations = [
        migrations.CreateModel(
            name="ExamSitting",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("code", models.CharField(max_length=32, unique=True)),
                ("title", models.CharField(max_length=128)),
                ("day", models.PositiveSmallIntegerField()),
                ("start", models.CharField(max_length=5)),
                ("end", models.CharField(max_length=5)),
                ("invigilator", models.CharField(blank=True, default="", max_length=128)),
                ("expected_strength", models.PositiveIntegerField(default=0)),
                ("status", models.CharField(choices=[("planned", "Planned"), ("seated", "Seated"), ("cancelled", "Cancelled")], default="planned", max_length=10)),
                ("created_by", models.CharField(blank=True, default="", max_length=128)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("room", models.ForeignKey(on_delete=models.PROTECT, related_name="exam_sittings", to="scheduler.room")),
                ("session", models.ForeignKey(blank=True, null=True, on_delete=models.SET_NULL, related_name="exam_sittings", to="scheduler.session")),
            ],
            options={
                "ordering": ("day", "start", "code"),
                "indexes": [models.Index(fields=("day", "start"), name="exam_day_start_idx")],
            },
        ),
        migrations.CreateModel(
            name="Blackout",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("scope_kind", models.CharField(choices=[("global", "Everything"), ("room_type", "Room type"), ("department", "Department"), ("room", "One room")], default="global", max_length=12)),
                ("scope_value", models.CharField(blank=True, default="", max_length=32)),
                ("first_date", models.DateField()),
                ("last_date", models.DateField()),
                ("reason", models.CharField(blank=True, default="", max_length=200)),
                ("created_by", models.CharField(blank=True, default="", max_length=128)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "ordering": ("first_date",),
                "constraints": [
                    models.CheckConstraint(condition=models.Q(last_date__gte=models.F("first_date")), name="blackout_last_after_first"),
                ],
            },
        ),
        migrations.AddField(
            model_name="changerequest",
            name="kind",
            field=models.CharField(default="change", max_length=10),
        ),
        migrations.AddField(
            model_name="changerequest",
            name="counterpart_teacher",
            field=models.CharField(blank=True, default="", max_length=128),
        ),
        migrations.AddField(
            model_name="changerequest",
            name="counterpart_consent_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="termevent",
            name="kind",
            field=models.CharField(choices=[("event", "One-time event"), ("closure", "Closure"), ("booking", "Room booking")], default="event", max_length=10),
        ),
    ]
