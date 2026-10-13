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
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from scheduler.models import Session, Student, StudentEnrollment
from scheduler.models_section import Section
from scheduler.models_version import AppUser, TimetableVersion
from scheduler.reschedule_api import published_version, RescheduleError
from scheduler.services import department_scope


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
        # Student viewing their own timetable
        # Try to find student by user's erp_id or name
        user = request.user
        student = None
        
        # Try to match by erp_id
        if hasattr(user, 'app_profile') and user.app_profile.erp_id:
            student = Student.objects.filter(erp_id=user.app_profile.erp_id).first()
        
        # Try to match by name
        if not student:
            student = Student.objects.filter(
                Q(name__iexact=user.get_full_name()) |
                Q(name__iexact=user.username)
            ).first()
        
        # If still not found, show error
        if not student:
            messages.error(request, "No student record found for your account. Please contact your administrator.")
            return render(request, "student_timetable.html", {
                "student": None,
                "courses": [],
                "timetable": [],
                "can_edit": False,
            })
    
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
    except RescheduleError:
        version = None
    
    # Build timetable data
    courses = []
    timetable = []
    
    if version:
        # Get assignments for the student's enrolled sessions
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
    
    # Check if user can edit (admin/teacher)
    can_edit = request.user.is_staff or request.user.is_superuser
    
    context = {
        "student": student,
        "courses": courses,
        "timetable": timetable,
        "can_edit": can_edit,
        "semester": student.semester,
        "department": student.department,
        "version": version,
    }
    
    return render(request, "student_timetable.html", context)


@login_required
def student_list(request: HttpRequest) -> HttpResponse:
    """List all students (admin/teacher only)."""
    if not (request.user.is_staff or request.user.is_superuser):
        messages.error(request, "You don't have permission to view student lists.")
        return render(request, "student_list.html", {"students": []})
    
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
    
    context = {
        "students": students.order_by("department", "semester", "roll_number"),
        "departments": departments,
        "semesters": semesters,
        "current_department": department,
        "current_semester": semester,
        "search": search,
    }
    
    return render(request, "student_list.html", context)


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
    """Generate shareable link for student's timetable."""
    student = get_object_or_404(Student, id=student_id)
    if not AppUser.can_view_student(request.user, student):
        raise Http404  # a hidden row looks exactly like a missing one
    
    # Generate share token (in production, this would be a secure token)
    # For now, just use the student ID
    share_url = request.build_absolute_uri(
        reverse("ui:student_timetable", kwargs={"student_id": student_id})
    )
    
    context = {
        "student": student,
        "share_url": share_url,
    }
    
    return render(request, "student_share.html", context)
