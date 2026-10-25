"""Phase 4 data integrity: ImportBatch + ImportTemplate (4.2/4.3) + ErpDrift (4.4)."""
import django.utils.timezone
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("scheduler", "0029_session_required_features"),
    ]

    operations = [
        migrations.CreateModel(
            name="ImportBatch",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(max_length=32)),
                ("created_by", models.CharField(default="cli", max_length=128)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("written", models.PositiveIntegerField(default=0)),
                ("rejected", models.PositiveIntegerField(default=0)),
                ("rows", models.JSONField(default=list)),
                ("undone", models.BooleanField(default=False)),
                ("undone_at", models.DateTimeField(blank=True, null=True)),
                ("undone_by", models.CharField(blank=True, default="", max_length=128)),
            ],
            options={
                "ordering": ("-pk",),
            },
        ),
        migrations.CreateModel(
            name="ImportTemplate",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("kind", models.CharField(max_length=32)),
                ("name", models.CharField(max_length=64)),
                ("mapping", models.JSONField()),
                ("created_by", models.CharField(blank=True, default="", max_length=128)),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "ordering": ("kind", "name"),
                "constraints": [
                    models.UniqueConstraint(fields=("kind", "name"), name="unique_import_template_name"),
                ],
            },
        ),
        migrations.CreateModel(
            name="ErpDrift",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("entity", models.CharField(max_length=16)),
                ("code", models.CharField(max_length=32)),
                ("kind", models.CharField(choices=[("missing", "missing"), ("mismatch", "mismatch"), ("orphan", "orphan")], max_length=16)),
                ("db_value", models.CharField(blank=True, default="", max_length=64)),
                ("erp_value", models.CharField(blank=True, default="", max_length=64)),
                ("status", models.CharField(choices=[("open", "open"), ("resolved", "resolved"), ("ignored", "ignored")], default="open", max_length=16)),
                ("detected_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("resolved_by", models.CharField(blank=True, default="", max_length=128)),
                ("resolution", models.CharField(blank=True, default="", max_length=64)),
            ],
            options={
                "ordering": ("entity", "code"),
                "constraints": [
                    models.UniqueConstraint(condition=models.Q(status="open"),
                                            fields=("entity", "code", "kind"),
                                            name="unique_open_erp_drift"),
                ],
                "indexes": [
                    models.Index(fields=("status",), name="erpdrift_status_idx"),
                ],
            },
        ),
    ]
