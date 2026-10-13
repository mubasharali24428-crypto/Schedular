# Per-caller API tokens (fixes #36, #37) — `scheduler/models_token.py`.
#
# One row per API caller: a label for the access log, a sha256 hash (never the
# token), the scopes it may use, and an owner. This is what turns the single
# shared `SCHED_API_TOKEN` secret — where a leak was unlimited, unattributable
# read on every published timetable and could only be cut off by rotating it for
# everyone — into a credential you can name, scope and revoke individually.
#
# WHY THE DEPENDENCY IS 0016 EVEN THOUGH THIS FILE IS 0015: 0015 was reserved
# for this model, but `0016_encrypt_llm_apikey` landed against 0014 first
# (concurrent agent). Depending on 0014 here would leave TWO leaf nodes and
# `manage.py migrate` would refuse to run with "Conflicting migrations
# detected", so the graph is chained 0014 -> 0016 -> 0015 instead. Django
# orders on the dependency graph, not on the filename. Renumbering the pair is
# cosmetic and needs a single-line edit in one of the two files.
#
# Reversible: CreateModel only, no RunPython and no data operation. Unapply
# drops the table; nothing outside this model points at it.
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("scheduler", "0016_encrypt_llm_apikey"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ApiToken",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name="ID")),
                ("label", models.CharField(max_length=64)),
                ("token_hash", models.CharField(max_length=64, unique=True)),
                ("scopes", models.JSONField(default=list)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("expires_at", models.DateTimeField(blank=True, null=True)),
                ("revoked_at", models.DateTimeField(blank=True, null=True)),
                ("last_used_at", models.DateTimeField(blank=True, null=True)),
                ("user", models.ForeignKey(
                    blank=True, null=True,
                    on_delete=models.deletion.CASCADE,
                    related_name="api_tokens",
                    to=settings.AUTH_USER_MODEL,
                )),
            ],
            options={
                "ordering": ("-created_at",),
                "indexes": [models.Index(fields=["user"], name="apitoken_user_idx")],
            },
        ),
    ]
