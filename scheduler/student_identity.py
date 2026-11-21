"""Phase 5.8 — how an account reaches a Student row: explicit links only.

`linked_student(user)` is the single resolver the UI and the API both call.
Two deliberate bindings count, in order:
1. an APPROVED `StudentIdentityLink` (requested by the account against the
   student's ERP identity, accepted by an admin);
2. the operator-set `AppUser.erp_id` matched against `Student.erp_id` — an
   explicit admin binding, not a guess.
The `name__iexact` fallback is gone: a shared or guessed name no longer reads
someone's timetable.
"""
from __future__ import annotations

from django.utils import timezone
from django.db import transaction

from scheduler.models import Student
from scheduler.models_identity import StudentIdentityLink


def linked_student(user):
    """The Student this account may read as 'mine', or None."""
    if user is None or not getattr(user, "is_authenticated", False):
        return None
    link = StudentIdentityLink.objects.select_related("student").filter(user=user).first()
    if link is not None and link.status == "approved":
        return link.student
    profile = getattr(user, "app_profile", None)
    erp_id = getattr(profile, "erp_id", None) if profile is not None else None
    if erp_id:
        return Student.objects.filter(erp_id=erp_id).first()
    return None


@transaction.atomic
def request_identity_link(user, student, note: str = "") -> StudentIdentityLink:
    """Create (or re-open) the link request for this account + student."""
    from django.contrib.auth import get_user_model
    get_user_model().objects.select_for_update().get(pk=user.pk)
    link = StudentIdentityLink.objects.select_for_update().filter(user=user).first()
    if link is not None and link.student_id == student.pk and link.status != "denied":
        return link
    if link is None:
        link = StudentIdentityLink(user=user, student=student)
    else:
        link.student = student
        link.status = "pending"
    link.note = (note or "")[:200]
    link.requested_at = timezone.now()
    link.decided_at = None
    link.decided_by = ""
    link.save()
    return link


@transaction.atomic
def decide_identity_link(decider, pk: int, approved: bool) -> StudentIdentityLink:
    """Approve/deny a pending link (write-role caller; view owns the gate)."""
    if not decider or not (decider.is_staff or decider.is_superuser):
        raise ValueError("only an admin can decide identity links")
    link = StudentIdentityLink.objects.select_for_update().filter(pk=pk, status="pending").first()
    if link is None:
        raise ValueError(f"no pending link #{pk}")
    link.status = "approved" if approved else "denied"
    link.decided_at = timezone.now()
    link.decided_by = getattr(decider, "username", "") or "system"
    link.save(update_fields=["status", "decided_at", "decided_by"])
    return link
