"""A1 S5 — timetable versions (draft->published->archived) + reserved auth fields."""
from django.conf import settings
from django.db import models, router, transaction
from django.db.models.signals import pre_delete
from django.dispatch import receiver

VERSION_STATES = (("draft", "Draft"), ("published", "Published"), ("archived", "Archived"))

# P26 pinned default profile: weights=None solves exactly as before (1.0 =
# historical default; goldens byte-identical). Mirrored in help_text below.
DEFAULT_WEIGHTS = {"home_strength": 1.0}


class TimetableVersionQuerySet(models.QuerySet):
    def delete(self):
        from scheduler.models_assignments import PublishedImmutableError

        with transaction.atomic(using=self.db):
            states = self.order_by("pk").select_for_update().values_list("state", flat=True)
            if "published" in states:
                raise PublishedImmutableError("published snapshots are immutable (D2); archive instead")
            return super().delete()


class TimetableVersion(models.Model):
    objects = TimetableVersionQuerySet.as_manager()

    semester = models.CharField(max_length=16)
    department = models.CharField(max_length=32)
    state = models.CharField(max_length=10, choices=VERSION_STATES, default="draft")
    # 5.6: per-version solver choice. "" = no choice: the SCHED_SOLVER_ENGINE
    # env (default "heuristic") decides at solve time. "heuristic"/"cpsat" are
    # explicit per-version picks that win over the env. Recorded on every
    # SolveRun at solve time. (A "heuristic" default here used to shadow the
    # env for every new version.)
    engine = models.CharField(max_length=16, blank=True,
                              choices=(("", "server default"), ("heuristic", "heuristic"),
                                       ("cpsat", "cpsat")),
                              default="")
    weights = models.JSONField(null=True, blank=True, default=None,
                               help_text="Optional soft-weight profile, e.g. {\"home_strength\": 1.0}; null = pinned default.")
    created_at = models.DateTimeField(auto_now_add=True)
    # Phase 1 (P1.1): the optimistic-concurrency marker. A publish carries the
    # `updated_at` the admin's page rendered; a mismatch means the draft changed
    # under them and the publish refuses instead of solving stale data.
    updated_at = models.DateTimeField(auto_now=True)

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

    def delete(self, using=None, keep_parents=False):
        using = using or router.db_for_write(type(self), instance=self)
        # Isolate the cascade collector's savepoint=False transaction too.
        with transaction.atomic(using=using):
            return super().delete(using=using, keep_parents=keep_parents)


@receiver(pre_delete, sender=TimetableVersion, dispatch_uid="protect_published_timetable")
def protect_published_timetable(sender, instance, using, **kwargs):
    # Django's cascade collector bypasses Assignment.delete()/QuerySet.delete().
    # A parent signal covers instance deletes, bulk deletes and empty snapshots.
    from scheduler.models_assignments import PublishedImmutableError

    if (sender.objects.using(using).select_for_update()
            .filter(pk=instance.pk, state="published").exists()):
        raise PublishedImmutableError("published snapshots are immutable (D2); archive instead")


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

    class Meta:
        indexes = [
            models.Index(fields=("role",), name="appuser_role_idx"),
        ]

    @classmethod
    def for_user(cls, user):
        """Return the AppUser linked to `user`, creating it on first call."""
        if user is None or getattr(user, "pk", None) is None:
            return None
        username = (user.get_username() if hasattr(user, "get_username") else "") or ""
        obj, _ = cls.objects.get_or_create(user=user, defaults={"name": username})
        return obj

    @classmethod
    def department_of(cls, user):
        """Department code for `user`, or "" (None-safe; never raises)."""
        try:
            profile = cls.for_user(user)
        except Exception:
            return ""
        if profile is None:
            return ""
        return getattr(profile, "department", "") or ""

    # --- one resolution per question, shared by every read gate --------------
    # Adding can_view_department forced this block. Two answers to "which role
    # is this caller" or "which department is this caller in" is how the next
    # authorization incident happens, so both gates below answer those two
    # questions HERE and nowhere else, and both fail closed the same way.

    @classmethod
    def _viewer_role(cls, user) -> str:
        """role_of(user), or "" when it cannot be resolved (fail closed).

        Anonymous, None and a role lookup that raises all collapse to one
        deny-by-default value, so no gate can re-implement that entry test and
        drift away from it.
        """
        if user is None or not getattr(user, "is_authenticated", False):
            return ""
        try:
            from .security import role_of  # A0-owned; read-only use
            return role_of(user) or ""
        except Exception:
            return ""

    @classmethod
    def _viewer_department(cls, user) -> str:
        """The viewer's department code, "" when unknown (fail closed).

        The ONLY answer to "which department is this viewer in". It reads the
        linked AppUser row, and for_user() creates a lazy row carrying
        department="" for a user who was never linked -- so a legacy name-only
        AppUser is NOT adopted by a same-named username. That is the P41
        carried risk can_view_request already documents; here it lands on "",
        i.e. denied, which is the safe direction for it to land in.
        """
        try:
            return cls.department_of(user) or ""
        except Exception:
            return ""

    @classmethod
    def own_names(cls, user) -> list:
        """Every name `user` may be matched by, in P42 order.

        Linked AppUser.name first, then the auth username; either is accepted
        because fresh lazy profiles carry the username while legacy rows carry
        the display name. Compared exactly (no trimming) because that is what
        can_view_request has always compared -- a gate and the helper that
        produces its input must not disagree about what "my name" is.
        """
        try:
            profile = cls.for_user(user)
        except Exception:
            profile = None
        linked = (getattr(profile, "name", "") or "") if profile is not None else ""
        try:
            username = (user.get_username() if hasattr(user, "get_username") else "") or ""
        except Exception:
            username = ""
        return list(dict.fromkeys(name for name in (linked, username) if name))

    @classmethod
    def can_view_request(cls, user, change_request):
        """Dept-scoped read gate for a ChangeRequest (P42; fail-closed).

        admin -> True (everything). hod -> True iff the viewer's department
        equals the request's department (empty either side -> False).
        teacher -> True iff the request is theirs: linked AppUser.name OR
        auth username matches request.teacher (either accepted: fresh lazy
        profiles carry the username while legacy rows carry the display
        name). Anonymous/None/unknown role -> False.

        Semantics are unchanged since the audit that wired this into the queue.
        It now reaches for its role / department / name answers through the
        shared helpers above so it and can_view_department cannot drift apart.
        """
        role = cls._viewer_role(user)
        if not role:
            return False
        if change_request is None:
            return False
        if role == "admin":
            return True
        teacher = getattr(change_request, "teacher", "") or ""
        if not teacher:
            return False
        if role == "hod":
            try:
                viewer_dept = cls._viewer_department(user)
                # Request dept derives from the teacher's AppUser row when
                # resolvable, else "" (fail-closed). NOTE (P41 carried risk):
                # exact AppUser.name match only -- pre-P41 same-name seed rows
                # never auto-merge, and no name-based adoption happens here.
                row_dept = cls.objects.filter(name=teacher).values_list(
                    "department", flat=True).first()
            except Exception:
                return False
            return bool(viewer_dept) and bool(row_dept) and viewer_dept == row_dept
        if role == "teacher":
            return teacher in cls.own_names(user)
        return False

    @classmethod
    def can_view_department(cls, user, dept) -> bool:
        """Dept-scoped read gate for any object that belongs to ONE department.

        can_view_request cannot gate a Session, an AppUser row or a
        TimetableVersion: those carry a department code and nothing personal, so
        "is this change request yours?" is the wrong question for them and a
        request-shaped gate would answer it by accident. Same posture and the
        same fail-closed rules as its sibling:

        admin -> True for every department, including an unmapped/empty one.
        hod -> True iff the viewer's department equals `dept`.
        teacher -> True iff the viewer's own department equals `dept`.
        `dept` empty/unmapped, viewer department empty, anonymous, None or an
        unknown role -> False.

        Department codes are free text and compared exactly, the same way
        can_view_request compares them. A list view filters its queryset on
        this value, so the test that asserts list == predicate on a mixed
        dataset is what keeps the two spellings from drifting.
        """
        role = cls._viewer_role(user)
        if role == "admin":
            # Unconditional, dept="" and None included: an admin must still see
            # a Session whose dept is NULL because its sections span
            # departments. Failing closed here would hide unmapped rows from
            # the one role that can reconcile them.
            return True
        if role not in ("hod", "teacher"):
            return False
        viewer_dept = cls._viewer_department(user)
        target = dept or ""
        return bool(viewer_dept) and bool(target) and viewer_dept == target

    @classmethod
    def can_view_student(cls, user, student) -> bool:
        """Read gate for one Student row (name, e-mail, roll number, ERP id: personal data).

        admin -> True. hod -> True iff the viewer's department equals the student's.
        Anyone else -> True only for their own record: the viewer's linked
        AppUser.erp_id equals student.erp_id. Unlike can_view_department, a teacher is
        NOT admitted by department -- this row is about a person, not a department.
        Anonymous/None/unknown role, a missing student, or a blank ERP id on either
        side -> False. Callers answer a refusal with 404 (a hidden row looks exactly
        like a missing one), the same convention as can_view_request.
        """
        role = cls._viewer_role(user)
        if not role or student is None:
            return False
        if role == "admin":
            return True
        if role == "hod":
            viewer_dept = cls._viewer_department(user)
            if viewer_dept and viewer_dept == student.department:
                return True
        own = cls.objects.filter(user=user).values_list("erp_id", flat=True).first() or ""
        if own and own == student.erp_id:
            return True
        # 5.8: an approved explicit link is as binding as the operator-set
        # ERP id — the name fallback that used to live in the views is gone.
        from scheduler.models_identity import StudentIdentityLink

        return StudentIdentityLink.objects.filter(
            user=user, student=student, status="approved").exists()

    def __str__(self) -> str:
        return f"{self.name}:{self.role}"
