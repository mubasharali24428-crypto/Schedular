"""Phase 5 hardening: per-version engine (5.6), token counters (5.2),
request decision stamps (5.5), ErrorEvent (5.3), StudentIdentityLink (5.8)."""
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("scheduler", "0030_phase4_integrity"),
    ]

    operations = [
        migrations.AddField(
            model_name="timetableversion",
            name="engine",
            field=models.CharField(choices=[("heuristic", "heuristic"), ("cpsat", "cpsat")],
                                   default="heuristic", max_length=16),
        ),
        migrations.AddField(
            model_name="apitoken",
            name="request_count",
            field=models.BigIntegerField(default=0),
        ),
        migrations.AddField(
            model_name="changerequest",
            name="decided_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name="ErrorEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("at", models.DateTimeField(default=django.utils.timezone.now)),
                ("logger_name", models.CharField(max_length=128)),
                ("level", models.CharField(max_length=10)),
                ("path", models.CharField(blank=True, default="", max_length=200)),
                ("status", models.PositiveIntegerField(blank=True, null=True)),
                ("request_id", models.CharField(blank=True, default="", max_length=64)),
                ("exc_type", models.CharField(blank=True, default="", max_length=128)),
                ("message", models.TextField(blank=True, default="")),
            ],
            options={
                "ordering": ("-at",),
                "indexes": [
                    models.Index(fields=("request_id",), name="errorevent_rid_idx"),
                ],
            },
        ),
        migrations.CreateModel(
            name="StudentIdentityLink",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("status", models.CharField(choices=[("pending", "pending"), ("approved", "approved"), ("denied", "denied")], default="pending", max_length=10)),
                ("note", models.CharField(blank=True, default="", max_length=200)),
                ("requested_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("decided_at", models.DateTimeField(blank=True, null=True)),
                ("decided_by", models.CharField(blank=True, default="", max_length=128)),
                ("student", models.ForeignKey(on_delete=models.CASCADE, related_name="identity_links", to="scheduler.student")),
                ("user", models.OneToOneField(on_delete=models.CASCADE, related_name="student_link", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "indexes": [
                    models.Index(fields=("status",), name="studentlink_status_idx"),
                ],
            },
        ),
    ]
