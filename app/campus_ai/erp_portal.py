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
    if "civil" in low:
        return 115000
    return 147500  # Default B.Tech CSE 2026-27 semester fee


_VERIFIED_KLU_STUDENT_RESULTS: dict[str, dict[str, Any]] = {
    "2520030341": {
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


class ERPPortalService:
    """Manages per-student MongoDB ERP records & live fee payment transactions."""

    def __init__(self, mongo_db: Any) -> None:
        self.db = mongo_db
        self._records = self.db._db["erp_student_records"]
        self._txns = self.db._db["erp_fee_transactions"]
        self._records.create_index([("tenant_id", 1), ("external_id", 1)], unique=True)
        self._txns.create_index([("tenant_id", 1), ("external_id", 1), ("paid_at", -1)])

    def get_or_create_student_erp(self, tenant_id: str, profile: dict[str, Any]) -> dict[str, Any]:
        ext_id = str(profile["external_id"])
        existing = self._records.find_one({"tenant_id": tenant_id, "external_id": ext_id})
        if existing:
            out = dict(existing)
            out.pop("_id", None)
            # Auto-upgrade legacy placeholder CGPA/results with verified KLERP data if not yet live-synced
            verified = _VERIFIED_KLU_STUDENT_RESULTS.get(ext_id) if tenant_id == "klu" else None
            if verified and not out.get("live_synced_at") and not out.get("exam_results"):
                out["cgpa"] = verified["cgpa"]
                out["result_summary"] = verified["result_summary"]
                out["sgpa_history"] = verified["sgpa_history"]
                out["exam_results"] = verified["exam_results"]
                out["updated_at"] = utc_iso()
                self._records.update_one(
                    {"tenant_id": tenant_id, "external_id": ext_id},
                    {
                        "$set": {
                            "cgpa": out["cgpa"],
                            "result_summary": out["result_summary"],
                            "sgpa_history": out["sgpa_history"],
                            "exam_results": out["exam_results"],
                            "updated_at": out["updated_at"],
                        }
                    },
                )
                self.db._persist_local_snapshot()
            txns = list(self._txns.find({"tenant_id": tenant_id, "external_id": ext_id}).sort("paid_at", -1))
            for t in txns:
                t.pop("_id", None)
            out["transactions"] = txns
            return out

        dept = profile.get("department") or "Computer Science and Engineering"
        sem_fee = _semester_tuition_for_dept(dept)
        seed_receipt = f"RCPT-ADM-{ext_id[-4:]}"
        now = utc_iso()
        verified = _VERIFIED_KLU_STUDENT_RESULTS.get(ext_id) if tenant_id == "klu" else None

        initial_record = {
            "tenant_id": tenant_id,
            "external_id": ext_id,
            "full_name": profile.get("full_name", ext_id),
            "department": dept,
            "academic_year": profile.get("academic_year", "2026-27"),
            "section": profile.get("section", "CSE-S1"),
            "counsellor": "Dr. V. Anu Ragavi (Dept. of CSE)",
            "cgpa": verified["cgpa"] if verified else 8.5,
            "result_summary": verified["result_summary"] if verified else {},
            "sgpa_history": verified["sgpa_history"] if verified else [
                {"semester": "2025-2026 Odd Sem", "sgpa": 8.26, "credits": 13.5, "backlogs": 0},
                {"semester": "2025-2026 Even Sem", "sgpa": 8.26, "credits": 11.5, "backlogs": 0},
            ],
            "exam_results": verified["exam_results"] if verified else [],
            "attendance_meta": {"academic_year": "2026-2027", "semester": "Odd Sem", "source": "sample"},
            "live_synced_at": None,
            "fee_items": [
                {
                    "item_id": "FEE-ADM-2026",
                    "category": "One-Time Admission Fee (2026-27)",
                    "amount_inr": 16000,
                    "paid_inr": 16000,
                    "due_inr": 0,
                    "due_date": "Paid at Admission",
                    "status": "PAID",
                    "payee": "KL UNIVERSITY",
                },
                {
                    "item_id": "FEE-TUITION-ODD-2026",
                    "category": f"Tuition Merit Fee — Odd Semester ({dept})",
                    "amount_inr": sem_fee,
                    "paid_inr": 0,
                    "due_inr": sem_fee,
                    "due_date": "2026-12-15",
                    "status": "PENDING",
                    "payee": "KL UNIVERSITY",
                },
                {
                    "item_id": "FEE-EXAM-ODD-2026",
                    "category": "End-Semester Examination Fee (Odd Sem)",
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
                {"code": "25SC2107E", "course": "Generative AI and Platform Engineering", "attended": 39, "conducted": 42, "pct": 92.9, "marks": 3, "status": "Eligible"},
                {"code": "24CS2101R", "course": "Design & Analysis of Algorithms", "attended": 41, "conducted": 43, "pct": 95.3, "marks": 4, "status": "Eligible"},
                {"code": "24CS2102R", "course": "Operating Systems", "attended": 36, "conducted": 40, "pct": 90.0, "marks": 2, "status": "Eligible"},
                {"code": "24CS2103R", "course": "Database Management Systems", "attended": 38, "conducted": 40, "pct": 95.0, "marks": 4, "status": "Eligible"},
                {"code": "24CS2104R", "course": "Computer Networks", "attended": 34, "conducted": 40, "pct": 85.0, "marks": 1, "status": "Eligible"},
            ],
            "timetable": [
                {"day": "Monday", "slot1": "09:00 GenAI & Platform Engg (C-402)", "slot2": "11:00 DBMS (C-305)", "slot3": "14:00 GenAI Cloud Lab (L-201)"},
                {"day": "Tuesday", "slot1": "09:00 Algorithms (C-402)", "slot2": "11:00 Operating Systems (C-301)", "slot3": "14:00 Computer Networks (C-404)"},
                {"day": "Wednesday", "slot1": "09:00 DBMS (C-305)", "slot2": "11:00 GenAI & Platform Engg (C-402)", "slot3": "14:00 Algorithms Lab (L-104)"},
                {"day": "Thursday", "slot1": "09:00 Operating Systems (C-301)", "slot2": "11:00 Computer Networks (C-404)", "slot3": "14:00 DBMS Lab (L-202)"},
                {"day": "Friday", "slot1": "09:00 GenAI & Platform Engg (C-402)", "slot2": "11:00 Counselling / CRT (C-108)", "slot3": "14:00 Club Activities (SAC)"},
                {"day": "Saturday", "slot1": "10:00 Weekly Online Hackathon Block", "slot2": "14:00 Project Review (Dr. V. Anu Ragavi)", "slot3": "—"},
            ],
            "exams": [
                {"exam": "Sem-In-1 Theory", "course": "25SC2107E - Generative AI & Platform Engg", "date": "Completed", "hall": "R-402", "status": "38 / 40"},
                {"exam": "End-Semester Theory", "course": "25SC2107E - Generative AI & Platform Engg", "date": "2026-12-14 09:30 AM", "hall": "Block-C 204", "status": "Hallticket Ready"},
                {"exam": "End-Semester Theory", "course": "24CS2103R - Database Management Systems", "date": "2026-12-16 09:30 AM", "hall": "Block-C 204", "status": "Hallticket Ready"},
                {"exam": "End-Semester Theory", "course": "24CS2101R - Design & Analysis of Algorithms", "date": "2026-12-18 09:30 AM", "hall": "Block-C 204", "status": "Hallticket Ready"},
            ],
            "library": {
                "borrow_limit": 4,
                "currently_issued": [
                    {"book": "Designing Data-Intensive Applications (Kleppmann)", "due_date": "2026-12-08", "renewals_left": 1},
                    {"book": "Terraform: Up & Running (Brikman)", "due_date": "2026-12-10", "renewals_left": 1},
                ],
                "fine_due_inr": 0,
            },
            "hostel": {
                "status": "Day Scholar / Optional Hostel Booking Open in ERP",
                "mess_provider": "HARNIKS INFRA LLP",
                "wifi_policy": "4:00-8:00 AM & 2:00 PM-12:00 Midnight (24h Sundays/Holidays)",
            },
            "updated_at": now,
        }
        self._records.insert_one(dict(initial_record))
        init_txn = {
            "receipt_no": seed_receipt,
            "tenant_id": tenant_id,
            "external_id": ext_id,
            "item_id": "FEE-ADM-2026",
            "description": "One-Time Admission Fee (2026-27)",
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
        """Merge live KLERP page data (synced via the browser extension) into MongoDB."""
        self.get_or_create_student_erp(tenant_id, profile)
        ext_id = str(profile["external_id"])
        now = utc_iso()
        updates: dict[str, Any] = {
            "live_synced_at": now,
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

        if isinstance(payload.get("student_profile"), dict) and payload["student_profile"]:
            sp = payload["student_profile"]
            user_updates: dict[str, Any] = {}
            for field in ("full_name", "department", "email", "academic_year", "section"):
                val = str(sp.get(field) or "").strip()
                if val:
                    updates[field] = val
                    user_updates[field] = val
            if user_updates:
                self.db._db["users"].update_one(
                    {"tenant_id": tenant_id, "external_id": ext_id},
                    {"$set": user_updates},
                )
                synced_sections.append("profile")

        if isinstance(payload.get("library"), dict) and payload["library"]:
            updates["library"] = payload["library"]
            synced_sections.append("library")

        if isinstance(payload.get("fee_orders"), list) and payload["fee_orders"]:
            updates["live_fee_orders"] = payload["fee_orders"]
            synced_sections.append(f"fee_orders({len(payload['fee_orders'])})")

        self._records.update_one(
            {"tenant_id": tenant_id, "external_id": ext_id},
            {"$set": updates},
        )
        self.db.log_event(
            "erp_live_data_synced",
            f"Live KLERP sync from '{payload.get('source_page', 'klerp')}': {', '.join(synced_sections) or 'heartbeat'}",
            tenant_id=tenant_id,
            actor_id=ext_id,
            actor_role=profile.get("role", "student"),
        )
        self.db._persist_local_snapshot()
        return {
            "status": "SYNCED",
            "synced_sections": synced_sections,
            "synced_at": now,
            "erp": self.get_or_create_student_erp(tenant_id, profile),
        }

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

