"""Phase 2 (communication & trust): inbox, per-user prefs, request threads,
webhook endpoints; WebhookDelivery becomes one row per (event, url) so an
event can fan out to multiple subscribers, and gains backoff scheduling.
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

# Mirrors scheduler.models_notify.NOTIFY_EVENTS (migrations are self-contained).
NOTIFY_EVENT_CHOICES = [
    ("publish", "Publish / my timetable changed"),
    ("request_decided", "My request was decided"),
    ("request_comment", "Request thread activity"),
    ("repair", "Repair draft created"),
    ("pending_reminder", "Pending request reminders"),
    ("weekly_digest", "Weekly digest email"),
]


class Migration(migrations.Migration):

    dependencies = [
        ("scheduler", "0026_solverun_error"),
    ]

    operations = [
        migrations.AddField(
            model_name="changerequest",
            name="created_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="changerequest",
            name="reminded_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name="Notification",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_type", models.CharField(max_length=32)),
                ("title", models.CharField(max_length=200)),
                ("body", models.TextField(blank=True, default="")),
                ("url", models.CharField(blank=True, default="", max_length=300)),
                ("read_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                           related_name="notifications", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "indexes": [
                    models.Index(fields=("user", "read_at"), name="notif_user_read_idx"),
                    models.Index(fields=("user", "-created_at"), name="notif_user_created_idx"),
                ],
            },
        ),
        migrations.CreateModel(
            name="NotificationPreference",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event_type", models.CharField(choices=NOTIFY_EVENT_CHOICES, max_length=32)),
                ("inapp", models.BooleanField(default=True)),
                ("email", models.BooleanField(default=True)),
                ("user", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                           related_name="notify_prefs", to=settings.AUTH_USER_MODEL)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("user", "event_type"),
                                            name="unique_pref_per_user_event"),
                ],
            },
        ),
        migrations.CreateModel(
            name="ChangeRequestComment",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("author_name", models.CharField(blank=True, default="", max_length=128)),
                ("body", models.TextField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("author", models.ForeignKey(blank=True, null=True,
                                             on_delete=django.db.models.deletion.SET_NULL,
                                             related_name="+", to=settings.AUTH_USER_MODEL)),
                ("request", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                              related_name="comments", to="scheduler.changerequest")),
            ],
            options={
                "indexes": [
                    models.Index(fields=("request", "created_at"), name="crc_request_created_idx"),
                ],
            },
        ),
        migrations.CreateModel(
            name="WebhookEndpoint",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("label", models.CharField(max_length=100)),
                ("url", models.CharField(max_length=500)),
                ("_secret_encrypted", models.TextField(blank=True, default="", db_column="secret_encrypted")),
                ("active", models.BooleanField(default=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
        ),
        migrations.AlterField(
            model_name="webhookdelivery",
            name="event",
            field=models.ForeignKey(on_delete=django.db.models.deletion.CASCADE,
                                    related_name="deliveries", to="scheduler.publishevent"),
        ),
        migrations.AddField(
            model_name="webhookdelivery",
            name="next_attempt_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="webhookdelivery",
            constraint=models.UniqueConstraint(fields=("event", "url"),
                                               name="unique_delivery_per_event_url"),
        ),
    ]
