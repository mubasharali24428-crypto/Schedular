#!/usr/bin/env python
"""
Verification script for Phase 2 Export System Enhancement.

Tests the enhanced export functionality:
1. Professional PDF generation with analytics
2. Enhanced CSV export with additional columns
3. Export filters (department, semester)
4. Conflict detection
"""

import os
import sys
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

django.setup()

from export.build import build, to_csv
from export.formats import build_ics, build_pdf_html
from export.enhanced import (
    build_professional_pdf_html,
    build_enhanced_csv,
    detect_time_conflicts,
    compute_schedule_analytics,
    EXPORT_FORMATS,
    get_export,
)


# Sample test data
SAMPLE_ASSIGNMENTS = [
    {
        "session_id": "S001",
        "session": "CS501",
        "course": "Data Structures",
        "teacher": "Dr. Smith",
        "day": 0,
        "start": "09:00",
        "end": "10:30",
        "room": "L101",
        "room_type": "lab",
        "duration_min": 90,
        "part_index": 0,
    },
    {
        "session_id": "S002",
        "session": "CS502",
        "course": "Algorithms",
        "teacher": "Dr. Johnson",
        "day": 0,
        "start": "11:00",
        "end": "12:30",
        "room": "T201",
        "room_type": "theory",
        "duration_min": 90,
        "part_index": 0,
    },
    {
        "session_id": "S003",
        "session": "CS503",
        "course": "Database Systems",
        "teacher": "Dr. Williams",
        "day": 2,
        "start": "14:00",
        "end": "15:30",
        "room": "L102",
        "room_type": "lab",
        "duration_min": 90,
        "part_index": 0,
    },
]


def test_professional_pdf():
    """Test professional PDF generation."""
    print("🧪 Testing Professional PDF Generation...")
    
    # Test basic generation
    html = build_professional_pdf_html(SAMPLE_ASSIGNMENTS, version="Fall2024-CSE")
    assert html, "HTML should be generated"
    assert "<html" in html, "HTML should contain html tag"
    assert "Data Structures" in html, "HTML should contain course name"
    assert "L101" in html, "HTML should contain room"
    assert "Mon" in html, "HTML should contain day name"
    assert "fall2024-cse" in html.lower() or "Fall2024-CSE" in html, "HTML should contain version"
    print("   ✓ Professional PDF generated successfully")
    print(f"   ✓ HTML length: {len(html)} chars")
    
    # Test with analytics
    html_with_analytics = build_professional_pdf_html(
        SAMPLE_ASSIGNMENTS, version="Fall2024-CSE", include_analytics=True
    )
    assert "Schedule Analytics" in html_with_analytics, "HTML should contain analytics section"
    assert "Room Utilization" in html_with_analytics, "HTML should contain room utilization"
    assert "Recommendations" in html_with_analytics, "HTML should contain recommendations"
    print("   ✓ Analytics section included")
    
    # Test with filters
    html_filtered = build_professional_pdf_html(
        SAMPLE_ASSIGNMENTS, version="Fall2024-CSE",
        department="CSE", semester="Fall 2024"
    )
    assert "CSE" in html_filtered or "Computer" in html_filtered, "HTML should contain department"
    assert "Fall 2024" in html_filtered, "HTML should contain semester"
    print("   ✓ Department/semester filters applied")
    
    return True


def test_enhanced_csv():
    """Test enhanced CSV export."""
    print("🧪 Testing Enhanced CSV Export...")
    
    csv_content = build_enhanced_csv(SAMPLE_ASSIGNMENTS, version="Fall2024-CSE")
    assert csv_content, "CSV should be generated"
    
    # Normalize line endings (CSV uses CRLF per RFC 4180)
    lines = [line.replace("\r", "") for line in csv_content.strip().split("\n")]
    header = lines[0].split(",")
    assert "session_id" in header, "CSV should have session_id column"
    assert "course" in header, "CSV should have course column"
    assert "teacher" in header, "CSV should have teacher column"
    assert "room_type" in header, "CSV should have room_type column"
    assert "duration_min" in header, "CSV should have duration_min column"
    assert "part_index" in header, "CSV should have part_index column"
    print("   ✓ Enhanced CSV has all additional columns")
    
    # Verify row count
    assert len(lines) == 4, f"CSV should have 4 lines (header + 3 rows), got {len(lines)}"
    print("   ✓ CSV row count correct")
    
    # Verify data integrity
    assert "Data Structures" in csv_content, "CSV should contain course data"
    assert "L101" in csv_content, "CSV should contain room data"
    print("   ✓ Data integrity verified")
    
    return True


def test_conflict_detection():
    """Test time conflict detection."""
    print("🧪 Testing Time Conflict Detection...")
    
    # No conflicts case
    no_conflicts = detect_time_conflicts(SAMPLE_ASSIGNMENTS)
    assert len(no_conflicts) == 0, "Sample assignments should have no conflicts"
    print("   ✓ No false positives on clean data")
    
    # Conflict case (same room, overlapping times)
    conflicting = [
        {
            "session_id": "S001",
            "day": 0,
            "start": "09:00",
            "end": "10:30",
            "room": "L101",
        },
        {
            "session_id": "S004",
            "day": 0,
            "start": "10:00",
            "end": "11:30",
            "room": "L101",
        },
    ]
    conflicts = detect_time_conflicts(conflicting)
    assert len(conflicts) == 1, f"Should detect 1 conflict, got {len(conflicts)}"
    assert conflicts[0]["row1"] == "S001", "Conflict should involve S001"
    assert conflicts[0]["row2"] == "S004", "Conflict should involve S004"
    print("   ✓ Conflicts detected correctly")
    
    return True


def test_export_factory():
    """Test export factory functions."""
    print("🧪 Testing Export Factory...")
    
    # Test available formats
    assert "professional_pdf" in EXPORT_FORMATS, "professional_pdf should be available"
    assert "enhanced_csv" in EXPORT_FORMATS, "enhanced_csv should be available"
    print(f"   ✓ Available formats: {list(EXPORT_FORMATS.keys())}")
    
    # Test get_export function
    pdf = get_export("professional_pdf", SAMPLE_ASSIGNMENTS, version="test")
    assert pdf, "PDF export should work"
    assert "Data Structures" in pdf, "PDF should contain course data"
    print("   ✓ Professional PDF export via factory works")
    
    csv = get_export("enhanced_csv", SAMPLE_ASSIGNMENTS, version="test")
    assert csv, "CSV export should work"
    assert "Data Structures" in csv, "CSV should contain course data"
    print("   ✓ Enhanced CSV export via factory works")
    
    # Test invalid format
    try:
        get_export("invalid_format", SAMPLE_ASSIGNMENTS)
        assert False, "Should raise ValueError for invalid format"
    except ValueError as e:
        print(f"   ✓ Invalid format handled: {e}")
    
    return True


def test_analytics_computation():
    """Test schedule analytics computation."""
    print("🧪 Testing Analytics Computation...")
    
    analytics = compute_schedule_analytics(SAMPLE_ASSIGNMENTS)
    
    assert analytics["total_sessions"] == 3, f"Should have 3 sessions, got {analytics['total_sessions']}"
    assert "total_hours" in analytics, "Should have total_hours"
    assert len(analytics["rooms_used"]) > 0, "Should track rooms used"
    assert "day_coverage" in analytics, "Should have day coverage"
    assert "peak_hours" in analytics, "Should have peak hours"
    assert "recommendations" in analytics, "Should have recommendations"
    print("   ✓ Analytics computed correctly")
    
    # Check room utilization
    room_util = analytics.get("room_utilization", {})
    assert len(room_util) == 3, f"Should track 3 rooms, got {len(room_util)}"
    print(f"   ✓ Room utilization tracked: {list(room_util.keys())}")
    
    return True


def run_all_tests():
    """Run all export system tests."""
    print("🚀 Starting Phase 2 Export System Verification")
    print("=" * 60)
    
    tests = [
        ("Professional PDF Generation", test_professional_pdf),
        ("Enhanced CSV Export", test_enhanced_csv),
        ("Conflict Detection", test_conflict_detection),
        ("Export Factory", test_export_factory),
        ("Analytics Computation", test_analytics_computation),
    ]
    
    passed = 0
    failed = 0
    
    for test_name, test_func in tests:
        print(f"\n📋 Running: {test_name}")
        try:
            test_func()
            print(f"   ✅ PASSED")
            passed += 1
        except AssertionError as e:
            print(f"   ❌ FAILED: {str(e)}")
            failed += 1
        except Exception as e:
            print(f"   ❌ ERROR: {type(e).__name__}: {str(e)}")
            failed += 1
    
    print("\n" + "=" * 60)
    print(f"📊 Test Results: {passed} passed, {failed} failed")
    
    if failed == 0:
        print("🎉 All Phase 2 export tests passed!")
        return True
    else:
        print("⚠️  Some tests failed.")
        return False


if __name__ == "__main__":
    success = run_all_tests()
    sys.exit(0 if success else 1)
