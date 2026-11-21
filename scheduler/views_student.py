"""A3 S11 — Student-facing timetable views (Phase 2 Enhancement).

Student ERP integration: students can view their published timetables,
enrolled courses, and schedule information. Read-only access to published
versions only — students never see drafts or unpublished data.
"""

from __future__ import annotations

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpRequest, HttpResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from scheduler.models import Student, StudentEnrollment
from scheduler.models_identity import StudentIdentityLink
from scheduler.models_version import AppUser
from scheduler.student_identity import (
    decide_identity_link as linked_identity_decide,
    linked_student,
    request_identity_link as linked_identity_request,
)
from scheduler.student_timetable import student_timetable_data
from scheduler import services


@login_required
def student_timetable(request: HttpRequest, student_id: int = None) -> HttpResponse:
    """Student's personal timetable view.

    Shows the student's enrolled courses with their scheduled times,
    rooms, and teachers. Only published versions are shown.
    """
    # Determine which student to show
    if student_id:
        # Admin/teacher viewing a specific student
        student = get_object_or_404(Student, id=student_id)
    else:
        # 5.8: explicit bindings only — an approved identity link or the
        # operator-set ERP id on the profile. Name matching is gone: a shared
        # or guessed name no longer reads someone's timetable.
        student = linked_student(request.user)

        # If still not found, show error
        if not student:
            messages.error(request, "No student record is linked to your account. "
                                    "Request a link on the students page; an admin approves it.")
            return render(request, "student_timetable.html", {
                "student": None,
                "courses": [],
                "timetable": [],
                "can_edit": False,
            })
    
    if not AppUser.can_view_student(request.user, student):
        raise Http404  # a hidden row looks exactly like a missing one

    version, courses, timetable = student_timetable_data(student)
    
    # Check if user can edit (admin/teacher)
    can_edit = request.user.is_staff or request.user.is_superuser
    
    context = {
        "student": student,
        "courses": courses,
        # The page labelled the course count "Total Hours"; the real figure is
        # the sum of the scheduled blocks' minutes.
        "weekly_minutes": sum(int(course["duration_min"] or 0) for course in courses),
        "weekly_hours": divmod(sum(int(course["duration_min"] or 0) for course in courses), 60),
        "timetable": timetable,
        "can_edit": can_edit,
        # 1.8: a self-view offers "Share my timetable" (the /my/ics pattern —
        # the owner mints their own signed link); an admin-specified view
        # (students/<id>/) does not.
        "is_self": student_id is None,
        "semester": student.semester,
        "department": student.department,
        "version": version,
    }
    
    return render(request, "student_timetable.html", context)


@login_required
def student_list(request: HttpRequest) -> HttpResponse:
    """List all students (admin/teacher only) + the identity-link queue (5.8)."""
    if not (request.user.is_staff or request.user.is_superuser):
        return render(request, "student_list.html", {
            "students": [], "can_decide": False,
            "my_link": StudentIdentityLink.objects.filter(user=request.user).select_related("student").first(),
        })
    
    # Get filter parameters
    department = request.GET.get("department")
    semester = request.GET.get("semester")
    search = request.GET.get("q", "")
    
    # Build query
    students = Student.objects.filter(is_active=True)
    
    if department:
        students = students.filter(department=department)
    if semester:
        students = students.filter(semester=semester)
    if search:
        students = students.filter(
            Q(name__icontains=search) |
            Q(roll_number__icontains=search) |
            Q(erp_id__icontains=search)
        )
    
    # Get unique departments and semesters for filters
    departments = Student.objects.filter(is_active=True).values_list("department", flat=True).distinct()
    semesters = Student.objects.filter(is_active=True).values_list("semester", flat=True).distinct()
    
    from scheduler.views_ui import paginate
    # The enrollment importer will push this list into the thousands; page it now,
    # while there are two rows and no habits to break.
    page_rows = paginate(list(students.order_by("department", "semester", "roll_number")),
                         request, per_page=50, key="students")
    context = {
        **page_rows,
        "departments": departments,
        "semesters": semesters,
        "current_department": department,
        "current_semester": semester,
        "search": search,
        "pending_links": StudentIdentityLink.objects.filter(status="pending")
        .select_related("student", "user"),
        "can_decide": request.user.is_staff or request.user.is_superuser,
        "my_link": StudentIdentityLink.objects.filter(
            user=request.user, status="pending").select_related("student").first(),
    }

    return render(request, "student_list.html", context)


@login_required
@require_POST
def student_link_request(request: HttpRequest) -> HttpResponse:
    """5.8: any logged-in account asks to be linked to a student row."""
    raw = request.POST.get("student", "")
    roll = (request.POST.get("roll_number") or "").strip()
    student = Student.objects.filter(roll_number=roll).first() if roll else (
        Student.objects.filter(pk=int(raw)).first() if raw.isdigit() else None)
    if student is None:
        messages.error(request, "Choose a student to link to.")
        return redirect("ui:student_list")
    services.audit("identity_link_request", "Student", student.roll_number,
                   f"requested by {request.user.username}")
    link = linked_identity_request(request.user, student, request.POST.get("note", ""))
    messages.success(request, f"Link request for {student.roll_number} is pending "
                              f"(status: {link.status}).")
    return redirect("ui:student_list")


@login_required
@require_POST
def student_link_decide(request: HttpRequest, pk: int) -> HttpResponse:
    """5.8: an admin approves/denies a pending link."""
    if not (request.user.is_staff or request.user.is_superuser):
        messages.error(request, "Only admins decide identity links.")
        return redirect("ui:student_list")
    if request.POST.get("action") not in ("approve", "deny"):
        messages.error(request, "Choose approve or deny.")
        return redirect("ui:student_list")
    try:
        link = linked_identity_decide(request.user, pk, request.POST.get("action") == "approve")
    except ValueError as exc:
        messages.error(request, str(exc))
        return redirect("ui:student_list")
    services.audit("identity_link_decide", "Student",
                   link.student.roll_number,
                   f"{link.status} for {link.user.username}")
    messages.success(request, f"Link {link.status} for {link.user.username} "
                              f"→ {link.student.roll_number}.")
    return redirect("ui:student_list")


def student_public(request: HttpRequest, token: str) -> HttpResponse:
    """B1-2: sessionless, read-only timetable behind a signed widget token.

    No login: the signed `student:` widget token is the credential (same signer,
    TTL and revocation as `/widget/<token>.json`). The page carries times, courses
    and rooms only — no name, roll number, ERP id or teacher. A forged, expired,
    revoked or teacher token is a 404, so a caller cannot tell them apart, and
    there is no integer in the URL to walk.
    """
    from scheduler.widget_tokens import resolve

    resolved = resolve(token)
    if resolved is None or resolved[0] != "student":
        raise Http404
    student = Student.objects.filter(roll_number=resolved[1]).first()
    if student is None:
        raise Http404
    version, _, timetable = student_timetable_data(student)
    response = render(request, "student_public.html", {
        "timetable": timetable, "semester": student.semester,
        "department": student.department, "version": version,
        "breadcrumbs": [],  # the trail would echo the token (and the roll inside it)
    })
    response["Cache-Control"] = "private, no-store"
    response["X-Robots-Tag"] = "noindex"
    return response


@login_required
def student_courses(request: HttpRequest, student_id: int) -> HttpResponse:
    """Student's enrolled courses with detailed information."""
    student = get_object_or_404(Student, id=student_id)
    if not AppUser.can_view_student(request.user, student):
        raise Http404  # a hidden row looks exactly like a missing one
    
    # Get enrollments with related data
    enrollments = StudentEnrollment.objects.filter(
        student=student,
        is_active=True
    ).select_related('section', 'session').order_by('session__course')
    
    # Group by course
    courses = {}
    for enrollment in enrollments:
        course = enrollment.session.course
        if course not in courses:
            courses[course] = {
                "course": course,
                "sessions": [],
                "sections": set(),
                "teachers": set(),
            }
        courses[course]["sessions"].append(enrollment.session)
        courses[course]["sections"].add(enrollment.section.code)
        if enrollment.session.teacher:
            courses[course]["teachers"].add(enrollment.session.teacher)
    
    # Convert to list and sort
    course_list = sorted(courses.values(), key=lambda x: x["course"])
    
    context = {
        "student": student,
        "courses": course_list,
        "can_edit": request.user.is_staff or request.user.is_superuser,
    }
    
    return render(request, "student_courses.html", context)


@login_required
def student_schedule_share(request: HttpRequest, student_id: int) -> HttpResponse:
    """The share link for this student's timetable: a signed, expiring token.

    1.8: the raw-ID placeholder is gone — the only link this page hands out is
    the sessionless `/share/<token>/` URL (B1-2, `student_public`), minted the
    same way as `/my/ics/<token>/`: salted TimestampSigner, the feed TTL, and
    revocation at Settings → Feeds. Whoever `can_view_student` admits may mint
    (admin, the student's own HOD, or the linked student themselves) — the
    token encodes nothing those viewers don't already see, and the public page
    shows no name. Minting is an audited act either way.
    """
    student = get_object_or_404(Student, id=student_id)
    if not AppUser.can_view_student(request.user, student):
        raise Http404  # a hidden row looks exactly like a missing one

    from scheduler.widget_tokens import student_token

    share_url = request.build_absolute_uri(reverse(
        "ui:student_public", kwargs={"token": student_token(student.roll_number)}))
    services.audit("student_share_mint", "Student", student.roll_number,
                   f"share link minted by {request.user.username}")
    return render(request, "student_share.html", {"student": student, "share_url": share_url})
