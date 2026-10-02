"""A1 S5 — timetable versions (draft->published->archived) + reserved auth fields."""
from django.conf import settings
from django.db import models

VERSION_STATES = (("draft", "Draft"), ("published", "Published"), ("archived", "Archived"))

# P26 pinned default profile: weights=None solves exactly as before (1.0 =
# historical default; goldens byte-identical). Mirrored in help_text below.
DEFAULT_WEIGHTS = {"home_strength": 1.0}


class TimetableVersion(models.Model):
    semester = models.CharField(max_length=16)
    department = models.CharField(max_length=32)
    state = models.CharField(max_length=10, choices=VERSION_STATES, default="draft")
    weights = models.JSONField(null=True, blank=True, default=None,
                               help_text="Optional soft-weight profile, e.g. {\"home_strength\": 1.0}; null = pinned default.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        # Drafts are unlimited (Admin iterates); exactly one published version
        # per semester+department, so publishing supersedes instead of colliding.
        constraints = [
            models.UniqueConstraint(
                fields=("semester", "department"),
                condition=models.Q(state="published"),
                name="unique_published_per_term",
            )
        ]

    def __str__(self) -> str:
        return f"{self.semester}/{self.department}:{self.state}"


class AppUser(models.Model):
    """Auth deferred; fields reserved so no rework later."""

    name = models.CharField(max_length=128)
    role = models.CharField(max_length=16, default="teacher")
    erp_id = models.CharField(max_length=64, null=True, blank=True)
    # P41: nullable so this migration applies on DBs with existing rows
    # (incl. P40 wizard superusers, which have no AppUser row at all).
    # Existing rows are NOT backfilled — they keep user=NULL/department=""
    # and link lazily via for_user(). department is free text matching
    # Section.department codes; no FK by design (P42 owns the authz read).
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.CASCADE, related_name="app_profile",
    )
    department = models.CharField(max_length=64, blank=True, default="")

    @classmethod
    def for_user(cls, user):
        """Return the AppUser linked to `user`, creating it on first call."""
        if user is None or getattr(user, "pk", None) is None:
            return None
        username = (user.get_username() if hasattr(user, "get_username") else "") or ""
        obj, _ = cls.objects.get_or_create(user=user, defaults={"name": username})
        return obj

    def __str__(self) -> str:
        return f"{self.name}:{self.role}"
