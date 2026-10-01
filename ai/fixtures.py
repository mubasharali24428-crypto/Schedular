"""A4 S1 — ingest fixtures + goldens.

A4 owns `ai/` only and must not import another lane's live code before S10, so
these fixtures are self-contained: hand-authored input text, the anomalies each
fixture deliberately contains, and the rows the extractors must produce.

The "anomaly declared" rule is the point of this session: every defect in a
fixture is named in `anomalies` with the marker text that proves it is still
there, so a fixture cannot silently become easier and leave a stale golden
passing. `confidence` is left None on purpose — it is produced by the extractor
and asserted to be in range and stable, not pinned to a made-up number.
"""

from __future__ import annotations

FIXTURES = {
    "csv-basic": {
        "source": "csv",
        "note": "clean faculty export; the happy path",
        "text": (
            "course,section,teacher,strength,duration,room_type,dept\n"
            "CS101,CSE-A,t-rao,100,180,theory,CSE\n"
            "CS102 Lab,CSE-A,t-iyer,60,90,lab,CSE\n"
            "MA101,CSE-A,t-menon,120,90,theory,MATH\n"
            "ECE201,ECE-B,t-shah,80,120,theory,ECE\n"
        ),
        "anomalies": [],
        "golden": {
            "rows": [
                {"course": "CS101", "section": "CSE-A", "teacher": "t-rao", "strength": 100, "duration_min": 180, "room_type": "theory", "dept": "CSE"},
                {"course": "CS102 Lab", "section": "CSE-A", "teacher": "t-iyer", "strength": 60, "duration_min": 90, "room_type": "lab", "dept": "CSE"},
                {"course": "MA101", "section": "CSE-A", "teacher": "t-menon", "strength": 120, "duration_min": 90, "room_type": "theory", "dept": "MATH"},
                {"course": "ECE201", "section": "ECE-B", "teacher": "t-shah", "strength": 80, "duration_min": 120, "room_type": "theory", "dept": "ECE"},
            ],
            "confidence": None,
            "flag_codes": [],
        },
    },
    "csv-messy": {
        "source": "csv",
        "note": "real export: duplicates, blanks, a 45-minute block, a comment line",
        "text": (
            "# timetable export v2 (faculty pilot)\n"
            "course,section,teacher,strength,duration,room_type,dept\n"
            "CS101,CSE-A,t-rao,100,180,theory,CSE\n"
            "CS101,CSE-A,t-rao,100,180,theory,CSE\n"
            "CS102 Lab,CSE-A,t-iyer,,90,lab,CSE\n"
            "ME110,MECH-C,,40,45,theory,MECH\n"
            "PHY101,PHY-A,t-phy-1,50,180,lab,PHY\n"
        ),
        "anomalies": [
            {"code": "comment_line", "marker": "# timetable export v2"},
            {"code": "duplicate_row", "marker": "CS101,CSE-A,t-rao,100,180,theory,CSE\nCS101,CSE-A"},
            {"code": "missing_strength", "marker": "t-iyer,,90"},
            {"code": "missing_teacher", "marker": "ME110,MECH-C,,40"},
            {"code": "duration_out_of_range", "marker": "40,45,theory"},
        ],
        "golden": {
            "rows": [
                {"course": "CS101", "section": "CSE-A", "teacher": "t-rao", "strength": 100, "duration_min": 180, "room_type": "theory", "dept": "CSE"},
                {"course": "CS102 Lab", "section": "CSE-A", "teacher": "t-iyer", "strength": None, "duration_min": 90, "room_type": "lab", "dept": "CSE"},
                {"course": "ME110", "section": "MECH-C", "teacher": None, "strength": 40, "duration_min": 45, "room_type": "theory", "dept": "MECH"},
                {"course": "PHY101", "section": "PHY-A", "teacher": "t-phy-1", "strength": 50, "duration_min": 180, "room_type": "lab", "dept": "PHY"},
            ],
            "confidence": None,
            "flag_codes": ["comment_line", "duplicate_row", "missing_strength", "missing_teacher", "duration_out_of_range"],
        },
    },
    "doc-pasted": {
        "source": "document",
        "note": "text already lifted out of a PDF: page markers, OCR letter-O, a vacancy placeholder",
        "text": (
            "FACULTY OF SCIENCE - TIMETABLE (MOCK)\n"
            "page 1 of 2\n"
            "Course          Section   Teacher     Strength  Duration\n"
            "CS101           CSE-A     t-rao       100       180\n"
            "PHY1O1 Lab      PHY-A     t-phy-1     50        180\n"
            "page 2 of 2\n"
            "ME110           MECH-C    (vacant)    40        60\n"
            "ECE201          ECE-B     t-shah      80        120\n"
        ),
        "anomalies": [
            {"code": "page_marker", "marker": "page 1 of 2"},
            {"code": "ocr_digit", "marker": "PHY1O1"},
            {"code": "vacancy_placeholder", "marker": "(vacant)"},
        ],
        "golden": {
            "rows": [
                {"course": "CS101", "section": "CSE-A", "teacher": "t-rao", "strength": 100, "duration_min": 180, "room_type": None, "dept": None},
                {"course": "PHY101 Lab", "section": "PHY-A", "teacher": "t-phy-1", "strength": 50, "duration_min": 180, "room_type": None, "dept": None},
                {"course": "ME110", "section": "MECH-C", "teacher": None, "strength": 40, "duration_min": 60, "room_type": None, "dept": None},
                {"course": "ECE201", "section": "ECE-B", "teacher": "t-shah", "strength": 80, "duration_min": 120, "room_type": None, "dept": None},
            ],
            "confidence": None,
            "flag_codes": ["page_marker", "ocr_digit", "vacancy_placeholder", "missing_room_type"],
        },
    },
}

ROW_KEYS = ("course", "section", "teacher", "strength", "duration_min", "room_type", "dept")
INGEST_KEYS = ("rows", "confidence", "flags")


def names() -> list:
    return sorted(FIXTURES)


def load(name: str) -> dict:
    return FIXTURES[name]


def text_of(name: str) -> str:
    return FIXTURES[name]["text"]


def golden_of(name: str) -> dict:
    return FIXTURES[name]["golden"]


def anomalies_of(name: str) -> list:
    return FIXTURES[name]["anomalies"]
