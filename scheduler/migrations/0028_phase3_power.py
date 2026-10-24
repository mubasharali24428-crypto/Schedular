"""Phase 3 scheduling power tools: TeacherSkill (3.1) + TeacherAvailability (3.9)."""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("scheduler", "0027_phase2_notify"),
    ]

    operations = [
        migrations.CreateModel(
            name="TeacherSkill",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("teacher", models.CharField(max_length=128)),
                ("course", models.CharField(max_length=128)),
                ("note", models.CharField(blank=True, default="", max_length=256)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("teacher", "course"), name="unique_skill_per_teacher_course"),
                ],
                "indexes": [
                    models.Index(fields=("teacher",), name="teacherskill_teacher_idx"),
                    models.Index(fields=("course",), name="teacherskill_course_idx"),
                ],
            },
        ),
        migrations.CreateModel(
            name="TeacherAvailability",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("teacher", models.CharField(max_length=128)),
                ("day", models.PositiveSmallIntegerField(choices=[(0, "Mon"), (1, "Tue"), (2, "Wed"), (3, "Thu"), (4, "Fri"), (5, "Sat"), (6, "Sun")])),
                ("start", models.CharField(max_length=5)),
                ("end", models.CharField(max_length=5)),
                ("kind", models.CharField(choices=[("prefer", "Preferred"), ("avoid", "Avoided")], default="avoid", max_length=8)),
                ("note", models.CharField(blank=True, default="", max_length=256)),
            ],
            options={
                "ordering": ("teacher", "day", "start"),
                "constraints": [
                    models.UniqueConstraint(fields=("teacher", "day", "start", "end", "kind"), name="unique_availability_window"),
                ],
                "indexes": [
                    models.Index(fields=("teacher", "day"), name="availability_teacher_day_idx"),
                ],
            },
        ),
    ]
