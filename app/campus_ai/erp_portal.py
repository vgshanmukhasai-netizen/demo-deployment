"""Integrated Single-Sign-On (SSO) University ERP Portal backed by MongoDB.

When a student logs in once, their session authenticates BOTH:
  1. The Campus AI Assistant, AND
  2. The Integrated Campus ERP Portal (Fee Payments, Attendance Register,
     Exam Section, Hallticket, Time Tables, My CGPA, Hostel Management,
     Library, Courses, and Counselling Diary).

All ERP ledgers and fee payment transactions are persisted in MongoDB
(``erp_student_records`` and ``erp_fee_transactions`` collections) with
strict ``tenant_id`` + ``external_id`` isolation and zero data loss.
"""
from __future__ import annotations

import re
import secrets
from typing import Any

from .platform_db import create_sso_assertion, utc_iso

KLERP_BASE_URL = "https://newerp.kluniversity.in"

# Verified official KL University ERP (newerp.kluniversity.in) direct module routes
KLERP_MODULE_LINKS: dict[str, dict[str, Any]] = {
    "home": {
        "url": f"{KLERP_BASE_URL}/index.php?r=site%2Findexindi",
        "quick_links": [
            {"label": "ERP Home", "url": f"{KLERP_BASE_URL}/index.php?r=site%2Findexindi"},
            {"label": "My Profile", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentprofileinfo%2Fviewprofileindi"},
            {"label": "Registrar Circulars", "url": f"{KLERP_BASE_URL}/index.php?r=registraroffice%2Fregistrarofficecircularsvisibilitylistinfo%2Ftab_index_personal"},
        ],
    },
    "fee_payments": {
        "url": f"{KLERP_BASE_URL}/index.php?r=feepayments%2Fstudentfeeorderdetailsinfo%2Fmy_fee_orders",
        "quick_links": [
            {"label": "My Fee Orders & Payments", "url": f"{KLERP_BASE_URL}/index.php?r=feepayments%2Fstudentfeeorderdetailsinfo%2Fmy_fee_orders"},
            {"label": "Exam Fee Payment", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fmake_exam_fee_payment"},
            {"label": "No Dues & Fines", "url": f"{KLERP_BASE_URL}/index.php?r=nodues%2Fnoduesstudentdocumentsinfo%2Fmy_dues_fines_student"},
        ],
    },
    "attendance": {
        "url": f"{KLERP_BASE_URL}/index.php?r=studentattendance%2Fstudentdailyattendance%2Fsearchgetinput",
        "quick_links": [
            {"label": "Attendance Register", "url": f"{KLERP_BASE_URL}/index.php?r=studentattendance%2Fstudentdailyattendance%2Fsearchgetinput"},
            {"label": "CRT Attendance", "url": f"{KLERP_BASE_URL}/index.php?r=crt%2Fcrt-student-attendance-data%2Fattendance_student_view"},
        ],
    },
    "timetable": {
        "url": f"{KLERP_BASE_URL}/index.php?r=timetables%2Funiversitymasteracademictimetableview%2Findexstudentindisearch",
        "quick_links": [
            {"label": "Academic Time Table", "url": f"{KLERP_BASE_URL}/index.php?r=timetables%2Funiversitymasteracademictimetableview%2Findexstudentindisearch"},
        ],
    },
    "exams": {
        "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fsemendresult",
        "quick_links": [
            {"label": "Sem End Results", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fsemendresult"},
            {"label": "Download Hallticket", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fhallticket"},
            {"label": "Internal Marks", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fgetstudentinternalmarks"},
            {"label": "My CGPA", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fsearchgetmycgpa"},
            {"label": "View Answer Scripts", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fview_my_answer_scripts"},
            {"label": "Take Online Exam", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Ftakeexam"},
            {"label": "Exam Fee Payment", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fmake_exam_fee_payment"},
            {"label": "Quizzes", "url": f"{KLERP_BASE_URL}/index.php?r=quiz%2Fquizes%2Ftab_index_personal"},
        ],
    },
    "hallticket": {
        "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fhallticket",
        "quick_links": [
            {"label": "Download Hallticket", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fhallticket"},
            {"label": "Sem End Results", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fsemendresult"},
            {"label": "Exam Fee Payment", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fmake_exam_fee_payment"},
        ],
    },
    "cgpa": {
        "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fsearchgetmycgpa",
        "quick_links": [
            {"label": "My CGPA", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fsearchgetmycgpa"},
            {"label": "Internal Marks", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fgetstudentinternalmarks"},
            {"label": "Sem End Results", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentendexamresult%2Fsemendresult"},
        ],
    },
    "courses": {
        "url": f"{KLERP_BASE_URL}/index.php?r=courseregistration%2Fstudentcourseregistration%2Findex",
        "quick_links": [
            {"label": "Course Registration", "url": f"{KLERP_BASE_URL}/index.php?r=courseregistration%2Fstudentcourseregistration%2Findex"},
            {"label": "Certificate Course Reg.", "url": f"{KLERP_BASE_URL}/index.php?r=courseregistration%2Fstudentcourseregistration%2Fcertificate_course_registration"},
            {"label": "Course Assignments", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentcoursemappingmasterinfoview%2Fgetstudentcoursesassignments"},
            {"label": "Course Handouts", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentcoursemappingmasterinfoview%2Fgetstudentcourseshandouts"},
            {"label": "Course Material", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentcoursemappingmasterinfoview%2Fgetstudentcoursesmaterial"},
            {"label": "Course Feedback", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentcoursemappingmasterinfoview%2Fgetstudent_courses_for_fbk"},
            {"label": "Feedback Results", "url": f"{KLERP_BASE_URL}/index.php?r=feedback%2Ffeedbackstudentresultinfo%2Findexindi"},
            {"label": "Registrar Circulars", "url": f"{KLERP_BASE_URL}/index.php?r=registraroffice%2Fregistrarofficecircularsvisibilitylistinfo%2Ftab_index_personal"},
        ],
    },
    "library": {
        "url": f"{KLERP_BASE_URL}/index.php?r=library%2Fborrowers%2Fmy_circulation_history",
        "quick_links": [
            {"label": "Circulation History", "url": f"{KLERP_BASE_URL}/index.php?r=library%2Fborrowers%2Fmy_circulation_history"},
            {"label": "Library Dues History", "url": f"{KLERP_BASE_URL}/index.php?r=library%2Faccountlines%2Fmy_dues_history"},
            {"label": "Library Catalogue (Biblio)", "url": f"{KLERP_BASE_URL}/index.php?r=library%2Fbiblio%2Findex"},
        ],
    },
    "placements": {
        "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudent-career-choice-options-info%2Findex_mychoices",
        "quick_links": [
            {"label": "Career Choice", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudent-career-choice-options-info%2Findex_mychoices"},
            {"label": "CRT Courses List", "url": f"{KLERP_BASE_URL}/index.php?r=crt%2Fcrt-student-training-course-mapping%2Fmycrtcourseslist"},
            {"label": "CRT Attendance", "url": f"{KLERP_BASE_URL}/index.php?r=crt%2Fcrt-student-attendance-data%2Fattendance_student_view"},
            {"label": "Internships & Fellowships", "url": f"{KLERP_BASE_URL}/index.php?r=sac%2Fsac-internship-fellowship-student-details%2Fmyindex"},
            {"label": "Student Training Details", "url": f"{KLERP_BASE_URL}/index.php?r=sac%2Fsac-student-training-details%2Findexstudent"},
        ],
    },
    "hostel": {
        "url": f"{KLERP_BASE_URL}/index.php?r=site%2Findexindi",
        "quick_links": [
            {"label": "KLERP Home", "url": f"{KLERP_BASE_URL}/index.php?r=site%2Findexindi"},
            {"label": "My Fee Orders (Hostel/Mess)", "url": f"{KLERP_BASE_URL}/index.php?r=feepayments%2Fstudentfeeorderdetailsinfo%2Fmy_fee_orders"},
            {"label": "No Dues & Fines", "url": f"{KLERP_BASE_URL}/index.php?r=nodues%2Fnoduesstudentdocumentsinfo%2Fmy_dues_fines_student"},
        ],
    },
    "counselling": {
        "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentcouncellingdairy%2Fcounselling_diary_stuview",
        "quick_links": [
            {"label": "Counselling Diary", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentcouncellingdairy%2Fcounselling_diary_stuview"},
            {"label": "My Profile", "url": f"{KLERP_BASE_URL}/index.php?r=studentinfo%2Fstudentprofileinfo%2Fviewprofileindi"},
            {"label": "Club Registration (SAC)", "url": f"{KLERP_BASE_URL}/index.php?r=sac%2Fsac-student-act-club-registration%2Fmyindex"},
            {"label": "SAC Events", "url": f"{KLERP_BASE_URL}/index.php?r=sac%2Fsac-student-events-meta%2Findexstudent"},
            {"label": "My SIL Points", "url": f"{KLERP_BASE_URL}/index.php?r=sac%2Fsac-student-events-meta%2Fmysil_points"},
            {"label": "Project / Consultancy", "url": f"{KLERP_BASE_URL}/index.php?r=sac%2Fsac-student-project-consultancy-map-info%2Fmyindex"},
            {"label": "Raise Support Ticket", "url": f"{KLERP_BASE_URL}/index.php?r=ticketsupport%2Fticketingindentraisedinfo%2Findent_raise_personal"},
            {"label": "PhD Exit Survey", "url": f"{KLERP_BASE_URL}/index.php?r=phdscholars%2Fphdscholorexitsurveyinfo%2Findex"},
        ],
    },
}


def get_erp_module_url(tenant_id: str, module_id: str, fallback_url: str = KLERP_BASE_URL) -> str:
    """Return the exact ERP deep-link URL for a tenant and module."""
    if tenant_id == "klu":
        spec = KLERP_MODULE_LINKS.get(module_id) or KLERP_MODULE_LINKS["home"]
        return spec["url"]
    return fallback_url or KLERP_BASE_URL


def get_erp_module_quick_links(tenant_id: str, module_id: str, fallback_url: str = KLERP_BASE_URL) -> list[dict[str, str]]:
    """Return direct sub-page quick links for a tenant and ERP module."""
    if tenant_id == "klu":
        spec = KLERP_MODULE_LINKS.get(module_id) or KLERP_MODULE_LINKS["home"]
        return list(spec.get("quick_links", []))
    return [{"label": "Open ERP Portal", "url": fallback_url or KLERP_BASE_URL}]


ERP_MODULES_SPEC: list[dict[str, Any]] = [
    {"id": "home", "label": "Home Dashboard", "klerp_name": "Home", "klerp_url": KLERP_MODULE_LINKS["home"]["url"]},
    {"id": "fee_payments", "label": "Fee Payments", "klerp_name": "Fee Payments", "klerp_url": KLERP_MODULE_LINKS["fee_payments"]["url"]},
    {"id": "attendance", "label": "Attendance register", "klerp_name": "Attendance register", "klerp_url": KLERP_MODULE_LINKS["attendance"]["url"]},
    {"id": "exams", "label": "Exam Section", "klerp_name": "Exam Section", "klerp_url": KLERP_MODULE_LINKS["exams"]["url"]},
    {"id": "hallticket", "label": "Hallticket", "klerp_name": "Hallticket", "klerp_url": KLERP_MODULE_LINKS["hallticket"]["url"]},
    {"id": "timetable", "label": "Time Tables", "klerp_name": "Time Tables", "klerp_url": KLERP_MODULE_LINKS["timetable"]["url"]},
    {"id": "cgpa", "label": "My CGPA", "klerp_name": "My CGPA", "klerp_url": KLERP_MODULE_LINKS["cgpa"]["url"]},
    {"id": "courses", "label": "Academic Registration & Courses", "klerp_name": "Courses", "klerp_url": KLERP_MODULE_LINKS["courses"]["url"]},
    {"id": "placements", "label": "Career Choice & Placements", "klerp_name": "Career Choice", "klerp_url": KLERP_MODULE_LINKS["placements"]["url"]},
    {"id": "hostel", "label": "Hostel Management", "klerp_name": "Hostel Management", "klerp_url": KLERP_MODULE_LINKS["hostel"]["url"]},
    {"id": "library", "label": "Library", "klerp_name": "Library", "klerp_url": KLERP_MODULE_LINKS["library"]["url"]},
    {"id": "counselling", "label": "Counselling Diary & SAC", "klerp_name": "Counselling Diary", "klerp_url": KLERP_MODULE_LINKS["counselling"]["url"]},
]

INTENT_TO_ERP_PORTAL_MODULE: dict[str, str] = {
    "fees": "fee_payments",
    "scholarships": "fee_payments",
    "academics_rules": "attendance",
    "exams": "exams",
    "academic_calendar": "courses",
    "placements": "placements",
    "hostel": "hostel",
    "library": "library",
    "erp_help": "home",
    "events_clubs": "counselling",
    "transport": "counselling",
    "grievance_support": "counselling",
}

_NAV_INTENT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|launch|show|pay)\b.*\b(fee|fees|payment|tuition|dues)\b", re.I), "fee_payments"),
    (re.compile(r"\b(fee\s*payments?|pay\s+my\s+fees?)\b", re.I), "fee_payments"),
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|show|check)\b.*\b(attendance)\b", re.I), "attendance"),
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|download|show)\b.*\b(hall\s*ticket|admit\s*card)\b", re.I), "hallticket"),
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|show)\b.*\b(time\s*table|schedule)\b", re.I), "timetable"),
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|show|check)\b.*\b(cgpa|sgpa|grades?)\b", re.I), "cgpa"),
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|show)\b.*\b(exam\s*section|exams?|results?|marks)\b", re.I), "exams"),
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|show)\b.*\b(hostel)\b", re.I), "hostel"),
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|show)\b.*\b(library)\b", re.I), "library"),
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|show)\b.*\b(placement|career\s*choice|crt|internship)\b", re.I), "placements"),
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|show)\b.*\b(course\s*registration|courses?|assignments?|handouts?|materials?|circulars?)\b", re.I), "courses"),
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|show)\b.*\b(counselling|club|sil\s*points?|ticket|profile)\b", re.I), "counselling"),
    (re.compile(r"\b(open|go\s+to|redirect|take\s+me|launch)\b.*\b(erp)\b", re.I), "fee_payments"),
]


def detect_erp_navigation_request(question: str, predicted_intent: str) -> tuple[str, bool]:
    """Return ``(erp_module_id, should_auto_redirect)``."""
    for pat, mod in _NAV_INTENT_PATTERNS:
        if pat.search(question):
            # Auto-redirect when the user explicitly says open / redirect / go to / take me / launch / pay my fee
            explicit_nav = bool(re.search(r"\b(open|go\s+to|redirect|take\s+me|launch|pay\s+my\s+fees?)\b", question, re.I))
            return mod, explicit_nav
    if re.search(r"\bhall\s*ticket\b", question, re.I):
        return "hallticket", False
    if re.search(r"\btime\s*table\b", question, re.I):
        return "timetable", False
    if re.search(r"\bcgpa\b", question, re.I):
        return "cgpa", False
    if re.search(r"\b(fee|fees|tuition|scholarship|dues)\b", question, re.I):
        return "fee_payments", False
    if re.search(r"\battendance\b", question, re.I):
        return "attendance", False
    if re.search(r"\blibrary\b", question, re.I):
        return "library", False
    if re.search(r"\bhostel\b", question, re.I):
        return "hostel", False
    if re.search(r"\b(placement|crt|career\s*choice|internship)\b", question, re.I):
        return "placements", False
    if re.search(r"\b(exam|exams|result|results|marks)\b", question, re.I):
        return "exams", False
    return INTENT_TO_ERP_PORTAL_MODULE.get(predicted_intent, "fee_payments"), False


def _semester_tuition_for_dept(dept: str) -> int:
    low = (dept or "").lower()
    if "artificial intelligence" in low:
        return 140000
    if "information technology" in low:
        return 137500
    if "electronics" in low:
        return 127500
    if "mechanical" in low or "electrical" in low:
        return 117500
    if "civil" in low or "biotech" in low:
        return 115000
    if "mba" in low:
        return 145000
    if "mca" in low:
        return 95000
    if "bba" in low or "bca" in low or "b.com" in low:
        return 85000
    return 147500  # Default B.Tech CSE 2026-27 semester fee


def _branch_curriculum_template(dept: str) -> list[tuple[str, str]]:
    """Return branch-appropriate courses for initial schedule display before live KLERP sync."""
    low = (dept or "").lower()
    if "electronics" in low:
        return [
            ("25EC2101E", "Digital Design & Computer Architecture"),
            ("25EC2102R", "Analog Electronic Circuits"),
            ("25EC2103R", "Signals and Systems"),
            ("25EC2104R", "Electromagnetic Waves & Transmission Lines"),
            ("25MT2102E", "Probability & Stochastic Processes"),
        ]
    if "artificial intelligence" in low:
        return [
            ("25AD2101E", "Foundations of Machine Learning"),
            ("25SC2107E", "Generative AI and Platform Engineering"),
            ("25AD2103R", "Statistical Data Science"),
            ("25CS2103R", "Database Management Systems"),
            ("25AD2105R", "Deep Learning Architectures"),
        ]
    if "mechanical" in low:
        return [
            ("25ME2101R", "Engineering Thermodynamics"),
            ("25ME2102R", "Mechanics of Solids"),
            ("25ME2103R", "Manufacturing Processes"),
            ("25ME2104R", "Fluid Mechanics & Hydraulic Machines"),
            ("25SC1204E", "Computational Problem Solving"),
        ]
    if "electrical" in low:
        return [
            ("25EE2101R", "Electrical Circuit Analysis"),
            ("25EE2102R", "Electrical Machines - I"),
            ("25EE2103R", "Power Systems Engineering"),
            ("25EC2102R", "Analog & Digital Electronics"),
            ("25MT2101E", "Numerical Methods for Engineers"),
        ]
    if "civil" in low:
        return [
            ("25CE2101R", "Strength of Materials"),
            ("25CE2102R", "Structural Analysis"),
            ("25CE2103R", "Geotechnical Engineering"),
            ("25CE2104R", "Surveying & Geomatics"),
            ("25CE2105R", "Fluid Mechanics"),
        ]
    if "mba" in low or "bba" in low or "b.com" in low:
        return [
            ("25MB2101", "Financial Accounting & Reporting"),
            ("25MB2102", "Marketing Management"),
            ("25MB2103", "Organizational Behavior & HRM"),
            ("25MB2104", "Business Analytics & Decision Modeling"),
            ("25MB2105", "Corporate Finance"),
        ]
    return [
        ("25SC2107E", "Generative AI and Platform Engineering"),
        ("24CS2101R", "Design & Analysis of Algorithms"),
        ("24CS2102R", "Operating Systems"),
        ("24CS2103R", "Database Management Systems"),
        ("24CS2104R", "Computer Networks"),
    ]


_VERIFIED_KLU_STUDENT_RESULTS: dict[str, dict[str, Any]] = {
    "2520030341": {
        "counsellor": "Dr. V. Anu Ragavi (Dept. of CSE)",
        "cgpa": 8.5,
        "result_summary": {
            "registered_credits": 82,
            "declared_credits": 45,
            "obtained_credits": 45,
            "awaiting_credits": 37,
            "cumulative_points": 382.5,
            "awaiting_courses": [
                "25CS1302E", "25CS2103E", "25CS2104E", "25EC2206E", "25SC2107E",
                "25SP2104", "25FL2111E", "25CS2205E", "25CS2206E", "25CS2208E",
                "25CS2207E", "25UC0032E", "25UC0037",
            ],
        },
        "sgpa_history": [
            {"semester": "2025-2026 Odd Sem", "sgpa": 8.26, "credits": 13.5, "backlogs": 0},
            {"semester": "2025-2026 Even Sem", "sgpa": 8.26, "credits": 11.5, "backlogs": 0},
            {"semester": "2025-2026 Term3", "sgpa": 8.63, "credits": 16.0, "backlogs": 0},
        ],
        "exam_results": [
            {"code": "25CS1201E", "course": "FRONT END DEVELOPMENT FRAMEWORKS AND UI ENGINEERING", "grade": "A+", "grade_point": 9, "credits": 3, "promotion": "P", "academic_year": "2025-2026", "semester": "Term3"},
            {"code": "25EC2101E", "course": "DIGITAL DESIGN & COMPUTER ARCHITECTURE", "grade": "B+", "grade_point": 7, "credits": 3, "promotion": "P", "academic_year": "2025-2026", "semester": "Odd Sem"},
            {"code": "25FL1301E", "course": "GERMAN LANGUAGE PROFICIENCY - 1", "grade": "A", "grade_point": 8, "credits": 2, "promotion": "P", "academic_year": "2025-2026", "semester": "Term3"},
            {"code": "25MT1002E", "course": "DISCRETE MATHEMATICS", "grade": "A", "grade_point": 8, "credits": 4, "promotion": "P", "academic_year": "2025-2026", "semester": "Odd Sem"},
            {"code": "25MT1205E", "course": "MATHEMATICS FOR AI", "grade": "B+", "grade_point": 7, "credits": 4, "promotion": "P", "academic_year": "2025-2026", "semester": "Even Sem"},
            {"code": "25MT1306E", "course": "MATHEMATICS FOR DATA SCIENCE AND ANALYTICS", "grade": "A", "grade_point": 8, "credits": 4, "promotion": "P", "academic_year": "2025-2026", "semester": "Term3"},
            {"code": "25SC1104E", "course": "FUNDAMENTALS OF WEB DEVELOPMENT", "grade": "O", "grade_point": 10, "credits": 3.5, "promotion": "P", "academic_year": "2025-2026", "semester": "Even Sem"},
            {"code": "25SC1105E", "course": "PROBLEM SOLVING THROUGH PROGRAMMING (JAVA)", "grade": "A+", "grade_point": 9, "credits": 4.5, "promotion": "P", "academic_year": "2025-2026", "semester": "Odd Sem"},
            {"code": "25SC1204E", "course": "DATA STRUCTURES AND ALGORITHMS - 1", "grade": "A", "grade_point": 8, "credits": 4, "promotion": "P", "academic_year": "2025-2026", "semester": "Even Sem"},
            {"code": "25SC1305E", "course": "DATA STRUCTURES AND ALGORITHMS - 2", "grade": "A+", "grade_point": 9, "credits": 4, "promotion": "P", "academic_year": "2025-2026", "semester": "Term3"},
            {"code": "25SC1306E", "course": "COMPUTATIONAL FOUNDATIONS FOR ARTIFICIAL INTELLIGENCE", "grade": "A+", "grade_point": 9, "credits": 3, "promotion": "P", "academic_year": "2025-2026", "semester": "Term3"},
            {"code": "25UC0034", "course": "GLOBAL LOGIC BUILDING CONTEST PRACTICUM", "grade": "P", "grade_point": 10, "credits": 0, "promotion": "P", "academic_year": "2025-2026", "semester": "Odd Sem"},
            {"code": "25UC0035", "course": "GLOBAL LOGIC BUILDING CONTEST PRACTICUM", "grade": "P", "grade_point": 9, "credits": 0, "promotion": "P", "academic_year": "2025-2026", "semester": "Even Sem"},
            {"code": "25UC0036", "course": "GLOBAL LOGIC BUILDING CONTEST PRACTICUM", "grade": "P", "grade_point": 9, "credits": 0, "promotion": "P", "academic_year": "2025-2026", "semester": "Term3"},
            {"code": "25UC1102E", "course": "LANGUAGE SKILLS FOR ENGINEERS", "grade": "A+", "grade_point": 9, "credits": 2, "promotion": "P", "academic_year": "2025-2026", "semester": "Odd Sem"},
        ],
    },
}


def parse_raw_klerp_content(raw_content: str) -> dict[str, Any]:
    """Parse pasted KLERP page text or HTML (Profile, Sem End Results, Attendance, CGPA, Fee Orders)."""
    raw = (raw_content or "").strip()
    if not raw:
        return {}

    # Strip HTML tags for regex extraction while also parsing HTML tables if present
    plain = re.sub(r"<script[\s\S]*?</script>", " ", raw, flags=re.I)
    plain = re.sub(r"<style[\s\S]*?</style>", " ", plain, flags=re.I)
    plain_lines = re.sub(r"</(tr|p|div|li|h[1-6])>", "\n", plain, flags=re.I)
    plain_lines = re.sub(r"<t[dh][^>]*>", "\t", plain_lines, flags=re.I)
    plain_lines = re.sub(r"<[^>]+>", " ", plain_lines)
    plain_lines = (
        plain_lines.replace("&nbsp;", " ")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
    )
    compact = re.sub(r"\s+", " ", plain_lines).strip()

    out: dict[str, Any] = {"source_page": "manual_live_paste"}

    # Detect 10-digit KLU roll number if present on page
    roll_m = re.search(r"\b(2[0-9]{9})\b", compact)
    if roll_m:
        out["detected_roll_no"] = roll_m.group(1)

    # Student profile fields
    sp: dict[str, str] = {}
    name_m = re.search(r"(?:Student\s*Name|Candidate\s*Name)\s*[:\-]?\s*([A-Z][A-Za-z .]{2,55})(?=\s+(?:Roll|University|Program|Branch|Course|Father|Gender|Academic|Section|\d{9,10})|\t|\n|$)", plain_lines, re.I)
    if name_m:
        cand = re.sub(r"\s+", " ", name_m.group(1)).strip()
        if cand.lower() not in {"course code", "course name", "academic year"}:
            sp["full_name"] = cand
    dept_m = re.search(r"(?:Branch|Department|Programme)\s*[:\-]?\s*([A-Za-z &().,\-]{3,65})(?:\t|\n|$)", plain_lines, re.I)
    if dept_m:
        sp["department"] = re.sub(r"\s+", " ", dept_m.group(1)).strip()
    sec_m = re.search(r"(?:Section)\s*[:\-]?\s*([A-Za-z0-9\-]{1,16})(?:\t|\n|\s|$)", plain_lines, re.I)
    if sec_m:
        sp["section"] = sec_m.group(1).strip()

    # CGPA & Credits summary
    cgpa_m = re.search(r"CGPA\s*:\s*([0-9]+(?:\.[0-9]+)?)", compact, re.I)
    if cgpa_m:
        out["cgpa"] = float(cgpa_m.group(1))

    reg_cr = re.search(r"Registered\s+Credits\s*:\s*([0-9.]+)", compact, re.I)
    dec_cr = re.search(r"Result\s+Declared\s+Credits\s*:\s*([0-9.]+)", compact, re.I)
    obt_cr = re.search(r"Obtained\s+Credits\s*:\s*([0-9.]+)", compact, re.I)
    awt_cr = re.search(r"Result\s+Awaiting\s+Credits\s*:\s*([0-9.]+)", compact, re.I)
    cum_pt = re.search(r"Cumulative\s*:\s*([0-9.]+)", compact, re.I)
    not_dec = re.search(r"Result\s+Not\s+Yet\s+Declared\s*:\s*([A-Z0-9,\s]+?)(?:Degree|CGPA|S\.No|#|$)", compact, re.I)
    if any((reg_cr, dec_cr, obt_cr, awt_cr, cum_pt)):
        out["result_summary"] = {
            "registered_credits": float(reg_cr.group(1)) if reg_cr else 0,
            "declared_credits": float(dec_cr.group(1)) if dec_cr else 0,
            "obtained_credits": float(obt_cr.group(1)) if obt_cr else 0,
            "awaiting_credits": float(awt_cr.group(1)) if awt_cr else 0,
            "cumulative_points": float(cum_pt.group(1)) if cum_pt else 0,
            "awaiting_courses": [c.strip() for c in (not_dec.group(1).split(",") if not_dec else []) if c.strip()],
        }

    # Parse tab-separated rows for Exam Results or Attendance
    exam_rows: list[dict[str, Any]] = []
    att_rows: list[dict[str, Any]] = []
    for line in plain_lines.splitlines():
        cols = [re.sub(r"\s+", " ", c).strip() for c in re.split(r"\t+|\s{2,}", line.strip()) if c.strip()]
        if len(cols) < 4:
            continue
        # Check if row contains a KLU course code like 25SC2107E, 24CS2101R, 25UC0034
        code_idx = next((i for i, c in enumerate(cols) if re.match(r"^2[0-9][A-Z]{2}[0-9]{4}[A-Z]?$", c)), -1)
        if code_idx < 0:
            continue
        code = cols[code_idx]
        # Capture student name if column before course code is a student name (KLERP SemEndResult format: #, RollNo, Name, Code, Course, Grade, GP, Credits, Prom, Year, Sem)
        if code_idx >= 2 and re.match(r"^2[0-9]{9}$", cols[code_idx - 2]) and not sp.get("full_name"):
            sp["full_name"] = cols[code_idx - 1]
            out["detected_roll_no"] = cols[code_idx - 2]

        after = cols[code_idx + 1 :]
        if not after:
            continue
        course_title = after[0]
        rest = after[1:]

        # Sem End Result row detection: Grade (O, A+, A, B+, B, C, P, F, DT, NA) + numeric GP + Credits
        if len(rest) >= 3 and re.match(r"^(O|A\+|A|B\+|B|C|P|F|DT|NA|Ab)$", rest[0], re.I):
            try:
                gp = float(rest[1])
                cr = float(rest[2])
                prom = rest[3] if len(rest) >= 4 else "P"
                ay = rest[4] if len(rest) >= 5 else ""
                sem = rest[5] if len(rest) >= 6 else ""
                exam_rows.append(
                    {
                        "code": code,
                        "course": course_title,
                        "grade": rest[0].upper(),
                        "grade_point": gp,
                        "credits": cr,
                        "promotion": prom,
                        "academic_year": ay,
                        "semester": sem,
                    }
                )
                continue
            except ValueError:
                pass

        # Attendance row detection: numeric conducted / attended / percentage
        nums = []
        for token in rest:
            cleaned = token.replace("%", "").strip()
            if re.match(r"^[0-9]+(?:\.[0-9]+)?$", cleaned):
                nums.append(float(cleaned))
        if len(nums) >= 2:
            # Usually Conducted, Attended, Percentage (or Attended, Conducted, Percentage)
            n1, n2 = nums[0], nums[1]
            conducted = int(max(n1, n2))
            attended = int(min(n1, n2)) if conducted > 0 else 0
            pct = round(nums[2], 1) if len(nums) >= 3 and nums[2] <= 100 else (round((attended / conducted) * 100, 1) if conducted > 0 else 0.0)
            marks = 5 if pct >= 95 else 4 if pct >= 90 else 3 if pct >= 85 else 2 if pct >= 80 else 1 if pct >= 75 else 0
            att_rows.append(
                {
                    "code": code,
                    "course": course_title,
                    "attended": attended,
                    "conducted": conducted,
                    "pct": pct,
                    "marks": marks,
                    "status": "Eligible" if pct >= 75 else "Below 75%",
                }
            )

    if sp:
        out["student_profile"] = sp
    if exam_rows:
        out["exam_results"] = exam_rows
        sem_buckets: dict[str, dict[str, float]] = {}
        for r in exam_rows:
            k = f"{r['academic_year']} {r['semester']}".strip() or "Declared Term"
            b = sem_buckets.setdefault(k, {"pts": 0.0, "cr": 0.0, "backlogs": 0.0})
            if r["credits"] > 0:
                b["pts"] += r["grade_point"] * r["credits"]
                b["cr"] += r["credits"]
            if str(r["promotion"]).upper() not in {"P", "PASS"}:
                b["backlogs"] += 1
        out["sgpa_history"] = [
            {
                "semester": sem_k,
                "sgpa": round(b["pts"] / b["cr"], 2) if b["cr"] > 0 else 0.0,
                "credits": round(b["cr"], 1),
                "backlogs": int(b["backlogs"]),
            }
            for sem_k, b in sem_buckets.items()
        ]
        if "cgpa" not in out:
            tot_cr = sum(b["cr"] for b in sem_buckets.values())
            tot_pts = sum(b["pts"] for b in sem_buckets.values())
            if tot_cr > 0:
                out["cgpa"] = round(tot_pts / tot_cr, 2)
    if att_rows:
        out["attendance"] = att_rows
        out["attendance_meta"] = {"academic_year": "2026-2027", "semester": "Live Paste Sync"}

    return out


class ERPPortalService:
    """Manages per-student MongoDB ERP records & live real-time KLERP synchronization for EVERY roll number."""

    def __init__(self, mongo_db: Any) -> None:
        self.db = mongo_db
        self._records = self.db._db["erp_student_records"]
        self._txns = self.db._db["erp_fee_transactions"]
        self._records.create_index([("tenant_id", 1), ("external_id", 1)], unique=True)
        self._txns.create_index([("tenant_id", 1), ("external_id", 1), ("paid_at", -1)])

    def get_or_create_student_erp(self, tenant_id: str, profile: dict[str, Any]) -> dict[str, Any]:
        ext_id = str(profile["external_id"]).strip()
        existing = self._records.find_one({"tenant_id": tenant_id, "external_id": ext_id})
        if existing:
            out = dict(existing)
            out.pop("_id", None)
            # Always keep top-level identity fields synchronized with latest `users` record if updated
            latest_user = self.db.get_user(tenant_id, ext_id) or {}
            dirty_identity: dict[str, Any] = {}
            for fld in ("full_name", "department", "academic_year", "section"):
                uval = latest_user.get(fld)
                if uval and uval != out.get(fld) and not str(uval).startswith(("KLU Student (", "Student ")):
                    out[fld] = uval
                    dirty_identity[fld] = uval
            # Clean up any legacy single-student placeholder CGPA/SGPA on non-2520030341 records that haven't synced yet
            if (
                tenant_id == "klu"
                and ext_id not in _VERIFIED_KLU_STUDENT_RESULTS
                and not out.get("live_synced_at")
                and not out.get("exam_results")
                and out.get("cgpa") in (8.5, 9.18)
            ):
                out["cgpa"] = None
                out["sgpa_history"] = []
                out["result_summary"] = {}
                out["sync_state"] = "awaiting_live_erp_sync"
                dirty_identity.update(
                    {
                        "cgpa": None,
                        "sgpa_history": [],
                        "result_summary": {},
                        "sync_state": "awaiting_live_erp_sync",
                    }
                )
            if dirty_identity:
                self._records.update_one(
                    {"tenant_id": tenant_id, "external_id": ext_id},
                    {"$set": dirty_identity},
                )

            txns = list(self._txns.find({"tenant_id": tenant_id, "external_id": ext_id}).sort("paid_at", -1))
            for t in txns:
                t.pop("_id", None)
            out["transactions"] = txns
            return out

        dept = profile.get("department") or "Computer Science and Engineering"
        sem_fee = _semester_tuition_for_dept(dept)
        now = utc_iso()
        verified = _VERIFIED_KLU_STUDENT_RESULTS.get(ext_id) if tenant_id == "klu" else None
        branch_courses = _branch_curriculum_template(dept)

        initial_record = {
            "tenant_id": tenant_id,
            "external_id": ext_id,
            "full_name": profile.get("full_name", ext_id),
            "department": dept,
            "academic_year": profile.get("academic_year", "2026-27"),
            "section": profile.get("section", "S1"),
            "counsellor": verified["counsellor"] if verified else f"Academic Counsellor ({dept})",
            "cgpa": verified["cgpa"] if verified else None,
            "result_summary": verified["result_summary"] if verified else {},
            "sgpa_history": verified["sgpa_history"] if verified else [],
            "exam_results": verified["exam_results"] if verified else [],
            "sync_state": "verified_seed" if verified else "awaiting_live_erp_sync",
            "attendance_meta": {
                "academic_year": "2026-2027",
                "semester": "Odd Sem",
                "source": "verified_seed" if verified else "department_schedule_preview",
            },
            "live_synced_at": None,
            "fee_items": [
                {
                    "item_id": "FEE-ADM-2026",
                    "category": "One-Time Admission Fee",
                    "amount_inr": 16000,
                    "paid_inr": 16000,
                    "due_inr": 0,
                    "due_date": "Paid at Admission",
                    "status": "PAID",
                    "payee": "KL UNIVERSITY",
                },
                {
                    "item_id": "FEE-TUITION-ODD-2026",
                    "category": f"Semester Tuition Fee ({dept})",
                    "amount_inr": sem_fee,
                    "paid_inr": 0,
                    "due_inr": sem_fee,
                    "due_date": "2026-12-15",
                    "status": "PENDING",
                    "payee": "KL UNIVERSITY",
                },
                {
                    "item_id": "FEE-EXAM-ODD-2026",
                    "category": "End-Semester Examination Fee",
                    "amount_inr": 2500,
                    "paid_inr": 0,
                    "due_inr": 2500,
                    "due_date": "2026-12-05",
                    "status": "PENDING",
                    "payee": "KL UNIVERSITY",
                },
                {
                    "item_id": "FEE-HOSTEL-SEM1",
                    "category": "Hostel & Mess Instalment (Optional / If Allotted)",
                    "amount_inr": 68600,
                    "paid_inr": 0,
                    "due_inr": 68600,
                    "due_date": "2026-12-20",
                    "status": "OPTIONAL",
                    "payee": "HARNIKS INFRA LLP / KL UNIVERSITY",
                },
            ],
            "attendance": [
                {
                    "code": c_code,
                    "course": c_title,
                    "attended": 0 if not verified else 38,
                    "conducted": 0 if not verified else 40,
                    "pct": 0.0 if not verified else 95.0,
                    "marks": 0 if not verified else 4,
                    "status": "Sync Live from KLERP" if not verified else "Eligible",
                }
                for c_code, c_title in branch_courses
            ],
            "timetable": [
                {"day": "Monday", "slot1": f"09:00 {branch_courses[0][1]}", "slot2": f"11:00 {branch_courses[1][1]}", "slot3": f"14:00 {branch_courses[0][0]} Lab"},
                {"day": "Tuesday", "slot1": f"09:00 {branch_courses[2][1]}", "slot2": f"11:00 {branch_courses[3][1]}", "slot3": f"14:00 {branch_courses[4][1]}"},
                {"day": "Wednesday", "slot1": f"09:00 {branch_courses[1][1]}", "slot2": f"11:00 {branch_courses[0][1]}", "slot3": f"14:00 {branch_courses[2][0]} Lab"},
                {"day": "Thursday", "slot1": f"09:00 {branch_courses[3][1]}", "slot2": f"11:00 {branch_courses[4][1]}", "slot3": f"14:00 Skill / Project Studio"},
                {"day": "Friday", "slot1": f"09:00 {branch_courses[0][1]}", "slot2": "11:00 Counselling / CRT", "slot3": "14:00 SAC / Club Activities"},
                {"day": "Saturday", "slot1": "10:00 Practice / Coding Block", "slot2": "14:00 Mentor Review", "slot3": "—"},
            ],
            "exams": [
                {
                    "exam": "End-Semester Theory",
                    "course": f"{c_code} - {c_title}",
                    "date": "Check KLERP Schedule",
                    "hall": "KLERP Hallticket",
                    "status": "Hallticket Ready",
                }
                for c_code, c_title in branch_courses[:3]
            ],
            "library": {
                "borrow_limit": 4,
                "currently_issued": [],
                "fine_due_inr": 0,
            },
            "hostel": {
                "status": "Sync with KLERP or Optional Hostel Booking",
                "mess_provider": "HARNIKS INFRA LLP",
                "wifi_policy": "4:00-8:00 AM & 2:00 PM-12:00 Midnight (24h Sundays/Holidays)",
            },
            "updated_at": now,
        }
        self._records.insert_one(dict(initial_record))
        seed_receipt = f"RCPT-ADM-{ext_id[-4:]}"
        init_txn = {
            "receipt_no": seed_receipt,
            "tenant_id": tenant_id,
            "external_id": ext_id,
            "item_id": "FEE-ADM-2026",
            "description": "One-Time Admission Fee",
            "amount_inr": 16000,
            "payment_method": "ERP Online Banking",
            "paid_at": now,
            "status": "SUCCESS",
        }
        self._txns.insert_one(dict(init_txn))
        self.db._persist_local_snapshot()
        initial_record["transactions"] = [init_txn]
        return initial_record

    def pay_fee_item(
        self,
        *,
        tenant_id: str,
        profile: dict[str, Any],
        item_id: str,
        payment_method: str = "UPI / ERP Gateway",
    ) -> dict[str, Any]:
        """Process an ERP fee payment and persist receipt & updated ledger in MongoDB."""
        rec = self.get_or_create_student_erp(tenant_id, profile)
        ext_id = str(profile["external_id"])
        fee_items = rec["fee_items"]
        target = next((f for f in fee_items if f["item_id"] == item_id), None)
        if not target:
            raise KeyError(f"Fee item '{item_id}' not found")
        if int(target["due_inr"]) <= 0 or target["status"] == "PAID":
            raise ValueError("This fee item is already paid in full.")

        paid_amount = int(target["due_inr"])
        target["paid_inr"] = int(target["amount_inr"])
        target["due_inr"] = 0
        target["status"] = "PAID"

        now = utc_iso()
        receipt = f"RCPT-{secrets.token_hex(3).upper()}"
        txn = {
            "receipt_no": receipt,
            "tenant_id": tenant_id,
            "external_id": ext_id,
            "item_id": item_id,
            "description": target["category"],
            "amount_inr": paid_amount,
            "payment_method": payment_method,
            "paid_at": now,
            "status": "SUCCESS",
        }
        self._records.update_one(
            {"tenant_id": tenant_id, "external_id": ext_id},
            {"$set": {"fee_items": fee_items, "updated_at": now}},
        )
        self._txns.insert_one(dict(txn))
        self.db.log_event(
            "erp_fee_payment_recorded",
            f"Receipt {receipt}: Rs {paid_amount} paid for {item_id} via {payment_method}",
            tenant_id=tenant_id,
            actor_id=ext_id,
            actor_role=profile.get("role", "student"),
        )
        self.db._persist_local_snapshot()
        return {
            "status": "SUCCESS",
            "receipt": txn,
            "erp": self.get_or_create_student_erp(tenant_id, profile),
        }

    def sync_live_erp_data(
        self,
        *,
        tenant_id: str,
        profile: dict[str, Any],
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Merge live KLERP data (from Extension, Bookmarklet, Paste Sync, or Live API) into MongoDB."""
        self.get_or_create_student_erp(tenant_id, profile)
        ext_id = str(profile["external_id"]).strip()
        detected_roll = str(payload.get("detected_roll_no") or "").strip()
        if detected_roll and detected_roll.lower() != ext_id.lower():
            raise ValueError(
                f"Roll number mismatch: KLERP tab is logged into '{detected_roll}', "
                f"but Campus AI is logged into '{ext_id}'. Please log into KLERP as '{ext_id}' "
                f"or click 'Switch Campus AI to {detected_roll}'."
            )

        now = utc_iso()
        updates: dict[str, Any] = {
            "live_synced_at": now,
            "sync_state": "live_erp_synced",
            "updated_at": now,
        }
        synced_sections: list[str] = []

        if payload.get("cgpa") is not None:
            try:
                updates["cgpa"] = round(float(payload["cgpa"]), 2)
                synced_sections.append("cgpa")
            except (TypeError, ValueError):
                pass

        if isinstance(payload.get("result_summary"), dict) and payload["result_summary"]:
            updates["result_summary"] = payload["result_summary"]
            synced_sections.append("result_summary")

        if isinstance(payload.get("exam_results"), list) and payload["exam_results"]:
            updates["exam_results"] = payload["exam_results"]
            synced_sections.append(f"exam_results({len(payload['exam_results'])})")

        if isinstance(payload.get("sgpa_history"), list) and payload["sgpa_history"]:
            updates["sgpa_history"] = payload["sgpa_history"]

        if isinstance(payload.get("attendance"), list) and payload["attendance"]:
            updates["attendance"] = payload["attendance"]
            meta = dict(payload.get("attendance_meta") or {})
            meta["source"] = "klerp_live"
            meta["synced_at"] = now
            updates["attendance_meta"] = meta
            synced_sections.append(f"attendance({len(payload['attendance'])})")

        if isinstance(payload.get("timetable"), list) and payload["timetable"]:
            updates["timetable"] = payload["timetable"]
            synced_sections.append(f"timetable({len(payload['timetable'])})")

        if isinstance(payload.get("exams"), list) and payload["exams"]:
            updates["exams"] = payload["exams"]
            synced_sections.append(f"exams({len(payload['exams'])})")

        if payload.get("counsellor"):
            updates["counsellor"] = str(payload["counsellor"]).strip()
            synced_sections.append("counsellor")

        if isinstance(payload.get("student_profile"), dict) and payload["student_profile"]:
            sp = payload["student_profile"]
            user_updates: dict[str, Any] = {}
            for field in ("full_name", "department", "email", "academic_year", "section"):
                val = str(sp.get(field) or "").strip()
                if val:
                    updates[field] = val
                    user_updates[field] = val
            if sp.get("counsellor"):
                updates["counsellor"] = str(sp["counsellor"]).strip()
            if user_updates:
                self.db._db["users"].update_one(
                    {"tenant_id": tenant_id, "external_id_lower": ext_id.lower()},
                    {"$set": user_updates},
                )
                self.db._db["erp_identity_directory"].update_one(
                    {"tenant_id": tenant_id, "username_lower": ext_id.lower()},
                    {"$set": user_updates},
                )
                synced_sections.append("profile")

        if isinstance(payload.get("library"), dict) and payload["library"]:
            updates["library"] = payload["library"]
            synced_sections.append("library")

        if isinstance(payload.get("hostel"), dict) and payload["hostel"]:
            updates["hostel"] = payload["hostel"]
            synced_sections.append("hostel")

        if isinstance(payload.get("fee_items"), list) and payload["fee_items"]:
            updates["fee_items"] = payload["fee_items"]
            synced_sections.append(f"fee_items({len(payload['fee_items'])})")
        elif isinstance(payload.get("fee_orders"), list) and payload["fee_orders"]:
            updates["live_fee_orders"] = payload["fee_orders"]
            converted_items, converted_txns = self._convert_klerp_fee_orders(
                tenant_id=tenant_id, ext_id=ext_id, fee_orders=payload["fee_orders"], now=now
            )
            if converted_items:
                updates["fee_items"] = converted_items
            for tx in converted_txns:
                self._txns.update_one(
                    {"tenant_id": tenant_id, "external_id": ext_id, "receipt_no": tx["receipt_no"]},
                    {"$set": tx},
                    upsert=True,
                )
            synced_sections.append(f"fee_orders({len(payload['fee_orders'])})")

        self._records.update_one(
            {"tenant_id": tenant_id, "external_id": ext_id},
            {"$set": updates},
        )
        self.db.log_event(
            "erp_live_data_synced",
            f"Live ERP sync for {ext_id} from '{payload.get('source_page', 'klerp')}': {', '.join(synced_sections) or 'heartbeat'}",
            tenant_id=tenant_id,
            actor_id=ext_id,
            actor_role=profile.get("role", "student"),
        )
        self.db._persist_local_snapshot()
        return {
            "status": "SYNCED",
            "roll_no": ext_id,
            "synced_sections": synced_sections,
            "synced_at": now,
            "erp": self.get_or_create_student_erp(tenant_id, profile),
        }

    def _convert_klerp_fee_orders(
        self,
        *,
        tenant_id: str,
        ext_id: str,
        fee_orders: list[dict[str, Any]],
        now: str,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Convert scraped KLERP `my_fee_orders` table rows into structured `fee_items` & `transactions`."""
        items: list[dict[str, Any]] = []
        txns: list[dict[str, Any]] = []
        for idx, order in enumerate(fee_orders, start=1):
            cols = [str(c).strip() for c in (order.get("cols") or []) if str(c).strip()]
            if len(cols) < 3:
                continue
            joined = " | ".join(cols)
            low = joined.lower()
            # Extract largest plausible INR fee amount in row (between 100 and 1,000,000)
            amounts: list[int] = []
            for c in cols:
                num_str = re.sub(r"[^0-9.]", "", c.replace(",", ""))
                if re.match(r"^[0-9]+(?:\.[0-9]{1,2})?$", num_str):
                    val = int(round(float(num_str)))
                    if 100 <= val <= 1_000_000 and not (2020 <= val <= 2030) and str(val) != ext_id:
                        amounts.append(val)
            amount = max(amounts) if amounts else 0
            if amount <= 0:
                continue
            is_paid = any(w in low for w in ("success", "paid", "completed", "captured", "settled"))
            order_id_m = re.search(r"\b([A-Z0-9_-]{6,28})\b", joined)
            order_ref = order_id_m.group(1) if order_id_m else f"KLERP-ORD-{idx}"
            # Pick descriptive text column
            desc_candidates = [c for c in cols if len(c) > 4 and not c.isdigit() and c.lower() not in {"success", "paid", "pending", "failed"}]
            category = desc_candidates[0] if desc_candidates else f"KLERP Fee Order #{idx}"
            item_id = f"KLERP-FEE-{idx}"
            items.append(
                {
                    "item_id": item_id,
                    "category": category[:100],
                    "amount_inr": amount,
                    "paid_inr": amount if is_paid else 0,
                    "due_inr": 0 if is_paid else amount,
                    "due_date": "Paid on KLERP" if is_paid else "As per KLERP Order",
                    "status": "PAID" if is_paid else "PENDING",
                    "payee": "KL UNIVERSITY",
                }
            )
            if is_paid:
                txns.append(
                    {
                        "receipt_no": f"KLERP-{order_ref[:16]}",
                        "tenant_id": tenant_id,
                        "external_id": ext_id,
                        "item_id": item_id,
                        "description": category[:100],
                        "amount_inr": amount,
                        "payment_method": "KLERP Online Gateway",
                        "paid_at": now,
                        "status": "SUCCESS",
                    }
                )
        return items, txns

    def build_sso_handoff_token(self, tenant_id: str, profile: dict[str, Any], module: str, secret: str) -> str:
        import time

        return create_sso_assertion(
            {
                "tenant_id": tenant_id,
                "external_id": profile["external_id"],
                "full_name": profile["full_name"],
                "target_module": module,
                "exp": time.time() + 300,
            },
            secret,
        )

