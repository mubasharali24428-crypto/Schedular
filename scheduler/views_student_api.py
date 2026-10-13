"""A3 S11 — Student API endpoints (Phase 2 Enhancement).

REST API for student-facing timetable access and ERP integration.
"""

from __future__ import annotations

from functools import wraps

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import Http404, HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods

from scheduler.models import Student, StudentEnrollment
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.reschedule_api import published_version


def _api_login_required(view):
    """401 JSON for an anonymous caller.

    `/api/` is exempt from the session gate (the Ninja API carries its own token auth), so
    these views must authenticate themselves -- and before they look anything up, so a
    stranger cannot probe which ids exist.
    """
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return JsonResponse({"success": False, "error": "Authentication required"}, status=401)
        return view(request, *args, **kwargs)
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
        # Try to find student by user's erp_id or name
        user = request.user
        student = None
        
        if hasattr(user, 'app_profile') and user.app_profile.erp_id:
            student = Student.objects.filter(erp_id=user.app_profile.erp_id).first()
        
        if not student:
            student = Student.objects.filter(
                Q(name__iexact=user.get_full_name()) |
                Q(name__iexact=user.username)
            ).first()
        
        if not student:
            return JsonResponse({
                "success": False,
                "error": "No student record found"
            }, status=404)
    
    if not AppUser.can_view_student(request.user, student):
        raise Http404  # a hidden row looks exactly like a missing one

    # Get student's enrolled courses
    enrollments = StudentEnrollment.objects.filter(
        student=student,
        is_active=True
    ).select_related('section', 'session')
    
    # Get the published version for the student's semester/department
    try:
        version = published_version(student.semester, student.department)
    except Exception:
        version = None
    
    # Build timetable data
    courses = []
    timetable = []
    
    if version:
        enrolled_session_ids = set(
            enrollments.values_list('session_id', flat=True)
        )
        
        assignments = version.assignments.filter(
            session_id__in=enrolled_session_ids
        ).select_related('session', 'room')
        
        for assignment in assignments:
            session = assignment.session
            room = assignment.room
            
            course_data = {
                "session_id": session.id,
                "session_code": session.code,
                "course": session.course,
                "teacher": session.teacher,
                "duration_min": session.duration_min,
                "day": assignment.day,
                "start": assignment.start,
                "end": assignment.end,
                "room": room.code if room else None,
                "room_type": room.type if room else None,
                "part_index": assignment.part_index,
            }
            courses.append(course_data)
            
            # Group by day for timetable view
            day_name = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][assignment.day]
            timetable.append({
                "day": assignment.day,
                "day_name": day_name,
                "start": assignment.start,
                "end": assignment.end,
                "course": session.course,
                "teacher": session.teacher,
                "room": room.code if room else "TBD",
                "room_type": room.type if room else "theory",
            })
    
    # Sort timetable by day and start time
    timetable.sort(key=lambda x: (x["day"], x["start"]))
    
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
from django.urls import path

student_api_urls = [
    path("students/", student_list_api, name="student_list_api"),
    path("students/<int:student_id>/", student_timetable_api, name="student_timetable_api"),
    path("students/<int:student_id>/courses/", student_courses_api, name="student_courses_api"),
]