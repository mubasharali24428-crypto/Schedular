"""A3 S11 — Student API endpoints (Phase 2 Enhancement).

REST API for student-facing timetable access and ERP integration.
"""

from __future__ import annotations

from functools import wraps

from django.db.models import Q
from django.http import Http404, HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods

from scheduler.models import Student, StudentEnrollment
from scheduler.student_identity import linked_student
from scheduler.models_version import AppUser
from scheduler.student_timetable import student_timetable_data
from django.urls import path


def _api_login_required(view):
    """401 JSON for an anonymous caller.

    `/api/` is exempt from the session gate (the Ninja API carries its own token auth), so
    these views must authenticate themselves -- and before they look anything up, so a
    stranger cannot probe which ids exist.

    1.9: these paths are /api/v1/* too, so every response carries the same
    Deprecation/Sunset marking as the ninja lane, and every authenticated call
    counts toward the same per-version usage counter (the freeze decision's
    input — the student lane must not become invisible usage).
    """
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        from scheduler.api import apply_v1_deprecation_headers, record_api_version_usage

        if not request.user.is_authenticated:
            response: JsonResponse = JsonResponse(
                {"success": False, "error": "Authentication required"}, status=401)
        else:
            response = view(request, *args, **kwargs)
            record_api_version_usage(request)
        return apply_v1_deprecation_headers(response, request.path)
    return wrapped


@require_http_methods(["GET"])
@_api_login_required
def student_timetable_api(request: HttpRequest, student_id: int = None) -> JsonResponse:
    """Get student's timetable data.
    
    Returns the student's enrolled courses with their scheduled times,
    rooms, and teachers. Only published versions are returned.
    """
    # Determine which student to show
    if student_id:
        student = get_object_or_404(Student, id=student_id)
    else:
        # 5.8: explicit bindings only (approved link or operator-set ERP id);
        # the name__iexact fallback is removed.
        student = linked_student(request.user)

        if not student:
            return JsonResponse({
                "success": False,
                "error": "No student record is linked to this account"
            }, status=404)
    
    if not AppUser.can_view_student(request.user, student):
        raise Http404  # a hidden row looks exactly like a missing one

    version, courses, timetable = student_timetable_data(student)

    return JsonResponse({
        "success": True,
        "student": student.to_contract(),
        "courses": courses,
        "timetable": timetable,
        "version": {
            "id": version.id,
            "semester": version.semester,
            "department": version.department,
            "state": version.state,
            "created_at": version.created_at.isoformat(),
        } if version else None,
    })


@require_http_methods(["GET"])
@_api_login_required
def student_list_api(request: HttpRequest) -> JsonResponse:
    """Get list of students with optional filtering."""
    if not (request.user.is_staff or request.user.is_superuser):
        return JsonResponse({
            "success": False,
            "error": "Permission denied"
        }, status=403)
    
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
    
    student_list = [student.to_contract() for student in students.order_by("department", "semester", "roll_number")]
    
    return JsonResponse({
        "success": True,
        "students": student_list,
        "count": len(student_list),
    })


@require_http_methods(["GET"])
@_api_login_required
def student_courses_api(request: HttpRequest, student_id: int) -> JsonResponse:
    """Get student's enrolled courses with detailed information."""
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
        courses[course]["sessions"].append(enrollment.session.to_contract() if hasattr(enrollment.session, 'to_contract') else {
            "id": enrollment.session.id,
            "code": enrollment.session.code,
            "course": enrollment.session.course,
            "teacher": enrollment.session.teacher,
            "duration_min": enrollment.session.duration_min,
        })
        courses[course]["sections"].add(enrollment.section.code)
        if enrollment.session.teacher:
            courses[course]["teachers"].add(enrollment.session.teacher)
    
    # Convert to list and sort
    course_list = []
    for course, data in courses.items():
        course_list.append({
            "course": course,
            "sessions": data["sessions"],
            "sections": sorted(list(data["sections"])),
            "teachers": sorted(list(data["teachers"])),
        })
    
    course_list.sort(key=lambda x: x["course"])
    
    return JsonResponse({
        "success": True,
        "student": student.to_contract(),
        "courses": course_list,
    })


# URL configuration for student API

student_api_urls = [
    path("students/", student_list_api, name="student_list_api"),
    path("students/<int:student_id>/", student_timetable_api, name="student_timetable_api"),
    path("students/<int:student_id>/courses/", student_courses_api, name="student_courses_api"),
]