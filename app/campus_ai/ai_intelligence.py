"""AI Intelligence Engine — Suites 1 to 5 for Campus AI Multi-University Platform.

1. Predictive Academic & Detention Risk AI:
   - Live subject-wise Attendance Eligibility & Safe-Skip ("Bunk") Calculator
   - Target CGPA "What-If" Grade Predictor & Merit Scholarship Retention Checker
2. AI Placement, ATS Resume & Mock Interview Copilot:
   - Live Transcript-to-Career Matcher & Placement Tier Eligibility
   - Auto-Generated ATS Resume from MongoDB ERP Profile & Course Grades
   - Interactive Role-Specific AI Mock Interviewer & Rubric Evaluator
3. Multimodal Document / Circular AI & Multilingual Voice/Chat (EN / TE / HI):
   - Smart PDF/Text Circular, Syllabus & Notes Reader -> Deadlines, Flashcards & 5-MCQ Quiz
   - English, Telugu (తెలుగు) & Hindi (हिन्दी) multilingual response localizer
4. Agentic ERP Workflows & Smart Daily AI Briefing:
   - Personalized Daily Briefing (Today's Timetable, Attendance Alerts, Fee Deadlines)
   - Action-Taking Agent: Counsellor Condonation/Leave Letter Drafter, Support Ticket
     Creator, and 1-Click Fee Payment Action Proposals persisted in MongoDB
5. Admin AI Analytics, Knowledge-Gap Detector & Sentiment/Anomaly Monitor:
   - Detects unanswered / low-confidence student queries from MongoDB `chat_history`
   - 1-Click Auto-Draft & Live VectorStore FAQ Publisher + Grievance Sentiment Monitor
"""
from __future__ import annotations

import base64
import datetime as dt
import math
import re
import secrets
import zlib
from collections import Counter
from typing import Any

from .platform_db import utc_iso


# --------------------------------------------------------------------------- #
# Pure-Python PDF / Document Text Extractor (Serverless-Safe, Zero Native Deps)
# --------------------------------------------------------------------------- #
def extract_text_from_upload(filename: str, raw_text: str = "", base64_data: str = "") -> str:
    """Extract readable text from pasted content or base64-uploaded PDF/TXT/CSV/MD/HTML."""
    if raw_text and raw_text.strip():
        cleaned = re.sub(r"<script[\s\S]*?</script>", " ", raw_text, flags=re.I)
        cleaned = re.sub(r"<style[\s\S]*?</style>", " ", cleaned, flags=re.I)
        cleaned = re.sub(r"<[^>]+>", " ", cleaned)
        return re.sub(r"[ \t]+", " ", cleaned).strip()

    if not base64_data:
        return ""

    payload = base64_data.split(",", 1)[-1].strip()
    raw_bytes = base64.b64decode(payload)
    low_name = (filename or "").lower()

    if low_name.endswith(".pdf") or raw_bytes.startswith(b"%PDF"):
        chunks: list[str] = []
        # Decompress FlateDecode streams and extract PDF text operators (... ) Tj / TJ
        for m in re.finditer(rb"stream\r?\n([\s\S]*?)\r?\nendstream", raw_bytes):
            stream_data = m.group(1)
            for candidate in (stream_data, _try_zlib_decompress(stream_data)):
                if not candidate:
                    continue
                for txt_m in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)\s*Tj", candidate):
                    chunks.append(_decode_pdf_bytes(txt_m.group(1)))
                for arr_m in re.finditer(rb"\[([\s\S]*?)\]\s*TJ", candidate):
                    parts = [
                        _decode_pdf_bytes(p.group(1))
                        for p in re.finditer(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", arr_m.group(1))
                    ]
                    if parts:
                        chunks.append("".join(parts))
        extracted = " ".join(c for c in chunks if c.strip())
        if len(extracted.strip()) >= 25:
            return re.sub(r"\s+", " ", extracted).strip()
        # Fallback ASCII printable scan if custom font encoding was used
        ascii_runs = re.findall(rb"[A-Za-z0-9.,:;()/\- %]{6,}", raw_bytes)
        return " ".join(r.decode("latin-1", errors="ignore") for r in ascii_runs[:400])

    decoded = raw_bytes.decode("utf-8", errors="replace")
    decoded = re.sub(r"<[^>]+>", " ", decoded)
    return re.sub(r"[ \t]+", " ", decoded).strip()


def _try_zlib_decompress(data: bytes) -> bytes:
    for wbits in (zlib.MAX_WBITS, -zlib.MAX_WBITS):
        try:
            return zlib.decompress(data, wbits)
        except Exception:
            continue
    return b""


def _decode_pdf_bytes(raw: bytes) -> str:
    s = raw.replace(b"\\(", b"(").replace(b"\\)", b")").replace(b"\\n", b" ").replace(b"\\r", b" ")
    return s.decode("latin-1", errors="ignore")


# --------------------------------------------------------------------------- #
# Role & Mock Interview Question Bank (Suite 2)
# --------------------------------------------------------------------------- #
CAREER_TRACKS: list[dict[str, Any]] = [
    {
        "id": "sde",
        "title": "Software Development Engineer (SDE / Full-Stack)",
        "min_cgpa": 7.5,
        "course_keywords": ("data structures", "algorithms", "java", "programming", "web", "front end", "operating", "database"),
        "core_skills": ["Data Structures & Algorithms", "System Design", "REST / GraphQL APIs", "SQL & NoSQL (MongoDB)", "Git & CI/CD"],
    },
    {
        "id": "ai_ml",
        "title": "AI / Generative AI & Data Engineer",
        "min_cgpa": 8.0,
        "course_keywords": ("artificial intelligence", "generative ai", "machine learning", "data science", "mathematics", "statistics", "deep learning"),
        "core_skills": ["Python & NumPy", "RAG & Vector Databases", "LLM Prompting & Evaluation", "Probability & Linear Algebra", "AWS Bedrock / SageMaker"],
    },
    {
        "id": "cloud_devops",
        "title": "Cloud, DevOps & Platform Engineer",
        "min_cgpa": 7.0,
        "course_keywords": ("cloud", "platform", "networks", "operating", "security", "web", "database"),
        "core_skills": ["AWS (VPC, ECS, ALB, IAM, S3)", "Terraform IaC", "Docker & Containers", "GitHub Actions CI/CD", "CloudWatch Observability"],
    },
    {
        "id": "core_ece",
        "title": "Embedded Systems, VLSI & IoT Engineer",
        "min_cgpa": 7.0,
        "course_keywords": ("digital design", "computer architecture", "vlsi", "signals", "analog", "electronic", "embedded", "iot"),
        "core_skills": ["Digital Logic & Computer Architecture", "Verilog / SystemVerilog", "Embedded C & RTOS", "Microcontrollers & SoC", "Signal Processing"],
    },
    {
        "id": "analyst",
        "title": "Product, FinTech & Business Technology Analyst",
        "min_cgpa": 6.5,
        "course_keywords": ("analytics", "financial", "marketing", "management", "data", "mathematics", "language"),
        "core_skills": ["SQL & Data Visualization", "Product Metrics & A/B Testing", "Business Case Modeling", "Stakeholder Communication", "Excel & Python Analytics"],
    },
]

MOCK_INTERVIEW_BANK: dict[str, list[dict[str, Any]]] = {
    "sde": [
        {
            "qid": "sde-1",
            "question": "Design a scalable URL shortener or Campus ERP Fee Payment API that prevents duplicate double-charges under high exam-deadline traffic.",
            "rubric_keywords": ["idempotency", "database", "index", "cache", "hash", "transaction", "unique", "retry", "rate"],
            "model_answer": "Use an idempotency key per payment order stored with a unique index in MongoDB/PostgreSQL, atomic compare-and-set status transitions (PENDING -> PAID), Redis caching for read-heavy lookups, and exponential backoff on gateway webhooks.",
        },
        {
            "qid": "sde-2",
            "question": "Compare hash tables vs balanced BSTs vs B-Trees for indexing 10 million student attendance records, including time complexity.",
            "rubric_keywords": ["o(1)", "o(log n)", "range", "disk", "b-tree", "collision", "index", "memory", "query"],
            "model_answer": "Hash tables give O(1) average exact-key lookup but cannot serve range queries (e.g. attendance between dates). Balanced BSTs give O(log n) in-memory ordered traversal, while B-Trees optimize disk page reads with high fan-out for database indexes.",
        },
    ],
    "ai_ml": [
        {
            "qid": "aiml-1",
            "question": "How do you prevent hallucinations in a university RAG assistant when students ask about fee amounts, scholarship ranks, or exam dates?",
            "rubric_keywords": ["retrieval", "cosine", "threshold", "citation", "source", "ground", "chunk", "prompt", "fallback"],
            "model_answer": "Combine hybrid/TF-IDF + dense vector retrieval with a minimum similarity threshold, strict tenant metadata filtering, grounded system prompts requiring source citations, and deterministic refusal when confidence falls below threshold.",
        },
        {
            "qid": "aiml-2",
            "question": "Explain precision vs recall and why class imbalance breaks naive classifiers in intent detection across 17 campus categories.",
            "rubric_keywords": ["precision", "recall", "f1", "imbalance", "prior", "regularization", "softmax", "weights", "false"],
            "model_answer": "Precision measures exactness of positive predictions while recall measures coverage. Under severe class imbalance, uncalibrated priors bias toward majority/extreme classes; L2-regularized softmax logistic regression with balanced class weights stabilizes Macro-F1.",
        },
    ],
    "cloud_devops": [
        {
            "qid": "cloud-1",
            "question": "Walk through deploying a zero-data-loss containerized FastAPI + MongoDB application on AWS using Terraform.",
            "rubric_keywords": ["vpc", "private", "ecs", "alb", "documentdb", "s3", "backup", "iam", "state", "health"],
            "model_answer": "Provision a Multi-AZ VPC with public ALB subnets and private ECS Fargate + DocumentDB subnets, store Terraform state in encrypted S3 with locking, enforce least-privilege IAM roles, enable automated DocumentDB/S3 snapshots, and gate rollouts on ALB /health checks.",
        },
    ],
    "core_ece": [
        {
            "qid": "ece-1",
            "question": "Explain setup time and hold time violations in synchronous digital circuits and how you fix each in VLSI timing closure.",
            "rubric_keywords": ["setup", "hold", "clock", "skew", "delay", "flip-flop", "frequency", "buffer", "metastability"],
            "model_answer": "Setup time requires data to stabilize before the clock edge (fixed by reducing combinational path delay, pipelining, or lowering clock frequency). Hold time requires data to remain stable after the clock edge (fixed by inserting delay buffers on fast paths, independent of clock period).",
        },
    ],
    "analyst": [
        {
            "qid": "ba-1",
            "question": "Student fee payment drop-offs spiked by 25% on mobile browsers this week. How would you diagnose the root cause and prioritize fixes?",
            "rubric_keywords": ["funnel", "segment", "latency", "error", "gateway", "upi", "cohort", "hypothesis", "metric"],
            "model_answer": "Segment the conversion funnel step-by-step (Login -> Fee Ledger -> Gateway Redirect -> UPI Callback) by OS/browser, correlate drop-off timestamps with HTTP 4xx/5xx or gateway timeout logs, validate top hypotheses, and ship the highest-impact friction fix first.",
        },
    ],
}


# --------------------------------------------------------------------------- #
# Multilingual Phrasebook & Dynamic Summary Translator (Suite 3: EN / TE / HI)
# --------------------------------------------------------------------------- #
_MULTILINGUAL_HEADERS: dict[str, dict[str, str]] = {
    "te": {
        "lang_name": "తెలుగు (Telugu)",
        "prefix": "🇮🇳 తెలుగు సారాంశం (Telugu Summary):",
        "fees": "మీ ఫీజు మరియు స్కాలర్‌షిప్ వివరాలు క్రింద ఇవ్వబడ్డాయి.",
        "attendance": "కనీసం 75% హాజరు (Attendance) పరీక్షలకు తప్పనిసరి.",
        "cgpa": "మీ ERP గ్రేడ్ మరియు CGPA సమాచారం ఇక్కడ ఉంది.",
        "general": "ధృవీకరించబడిన యూనివర్సిటీ ERP సమాచారం ప్రకారం సమాధానం:",
        "roll": "రోల్ నంబర్",
        "pending_fee": "పెండింగ్ ఫీజు",
        "help": "మరిన్ని వివరాల కోసం క్రింది ERP లింక్‌పై క్లిక్ చేయండి.",
    },
    "hi": {
        "lang_name": "हिन्दी (Hindi)",
        "prefix": "🇮🇳 हिन्दी सारांश (Hindi Summary):",
        "fees": "आपकी शुल्क (Fee) और छात्रवृत्ति का विवरण नीचे दिया गया है।",
        "attendance": "परीक्षा की पात्रता के लिए न्यूनतम 75% उपस्थिति (Attendance) अनिवार्य है।",
        "cgpa": "आपका ERP ग्रेड और CGPA विवरण यहाँ उपलब्ध है।",
        "general": "विश्वविद्यालय के सत्यापित ERP रिकॉर्ड के अनुसार उत्तर:",
        "roll": "रोल नंबर",
        "pending_fee": "बकाया शुल्क",
        "help": "सीधे ERP पोर्टल खोलने के लिए नीचे दिए गए बटन पर क्लिक करें।",
    },
}


def localize_answer(answer: str, lang: str, intent: str = "", roll_no: str = "") -> str:
    """Attach clear native Telugu or Hindi guidance when `lang` is `te` or `hi`."""
    code = (lang or "en").strip().lower()[:2]
    if code not in _MULTILINGUAL_HEADERS:
        return answer
    pack = _MULTILINGUAL_HEADERS[code]
    topic_line = pack["general"]
    if intent in {"fees", "scholarships"} or "Rs " in answer or "fee" in answer.lower():
        topic_line = pack["fees"]
    elif "attendance" in answer.lower() or "75%" in answer:
        topic_line = pack["attendance"]
    elif "cgpa" in answer.lower() or "sgpa" in answer.lower():
        topic_line = pack["cgpa"]

    # Extract key numbers (CGPA / % / Rs) so parents/students immediately see figures in the native header
    nums = re.findall(r"(?:Rs\s*[\d,]+|₹\s*[\d,]+|\d+(?:\.\d+)?%|\bCGPA\s*[=:]?\s*\d+(?:\.\d+)?)", answer, re.I)
    highlights = f" [{' · '.join(nums[:4])}]" if nums else ""
    roll_part = f" ({pack['roll']}: {roll_no})" if roll_no else ""
    return f"{pack['prefix']} {topic_line}{roll_part}{highlights}\n{pack['help']}\n\n---\n{answer}"


# --------------------------------------------------------------------------- #
# Main Campus AI Intelligence Service (Suites 1, 2, 3, 4, 5)
# --------------------------------------------------------------------------- #
class CampusAIIntelligenceService:
    """Orchestrates predictive, career, multimodal, agentic, and admin AI suites backed by MongoDB."""

    def __init__(self, mongo_db: Any, erp_portal: Any) -> None:
        self.db = mongo_db
        self.erp_portal = erp_portal
        self._tickets = self.db._db["erp_support_tickets"]
        self._study_packs = self.db._db["ai_study_packs"]
        self._interviews = self.db._db["ai_mock_interviews"]
        self._tickets.create_index([("tenant_id", 1), ("external_id", 1), ("created_at", -1)])
        self._tickets.create_index([("ticket_id", 1)], unique=True)
        self._study_packs.create_index([("tenant_id", 1), ("external_id", 1), ("created_at", -1)])
        self._interviews.create_index([("tenant_id", 1), ("external_id", 1), ("created_at", -1)])

    # =========================================================================
    # SUITE 1: PREDICTIVE ACADEMIC & DETENTION RISK AI
    # =========================================================================
    def analyze_academic_predictions(
        self,
        tenant_id: str,
        profile: dict[str, Any],
        *,
        target_cgpa: float = 9.0,
        target_attendance_pct: float = 75.0,
        upcoming_credits: float | None = None,
    ) -> dict[str, Any]:
        erp = self.erp_portal.get_or_create_student_erp(tenant_id, profile)
        target_att = max(50.0, min(99.0, float(target_attendance_pct))) / 100.0
        att_rows = erp.get("attendance") or []
        subject_forecasts: list[dict[str, Any]] = []
        at_risk_count = 0
        warning_count = 0
        has_live_counts = False

        for row in att_rows:
            cond = int(row.get("conducted") or 0)
            att = int(row.get("attended") or 0)
            pct = round((att / cond) * 100.0, 1) if cond > 0 else 0.0
            if cond > 0:
                has_live_counts = True
                need_75 = max(0, math.ceil((0.75 * cond - att) / 0.25)) if (att / cond) < 0.75 else 0
                need_85 = max(0, math.ceil((0.85 * cond - att) / 0.15)) if (att / cond) < 0.85 else 0
                need_90 = max(0, math.ceil((0.90 * cond - att) / 0.10)) if (att / cond) < 0.90 else 0
                need_target = (
                    max(0, math.ceil((target_att * cond - att) / max(0.01, 1.0 - target_att)))
                    if (att / cond) < target_att
                    else 0
                )
                safe_skips_75 = max(0, math.floor((att - 0.75 * cond) / 0.75)) if (att / cond) >= 0.75 else 0
                safe_skips_target = (
                    max(0, math.floor((att - target_att * cond) / target_att))
                    if (att / cond) >= target_att
                    else 0
                )
                if pct < 75.0:
                    risk = "CRITICAL_DETENTION_RISK"
                    at_risk_count += 1
                    advice = f"Attend next {need_75} consecutive classes to cross 75% eligibility."
                elif pct < 80.0:
                    risk = "WARNING_BORDERLINE"
                    warning_count += 1
                    advice = f"Only {safe_skips_75} safe absence buffer; attend {need_85} classes to reach 85% (3/5 marks)."
                else:
                    risk = "SAFE"
                    advice = f"Safe buffer: can miss up to {safe_skips_75} classes and stay >= 75% ({need_90} more classes for 90%)."
            else:
                need_75 = need_85 = need_90 = need_target = safe_skips_75 = safe_skips_target = 0
                risk = "AWAITING_LIVE_SYNC"
                advice = "Click '⚡ Sync Live ERP' to pull real conducted/attended counts from KLERP."

            subject_forecasts.append(
                {
                    "code": row.get("code", ""),
                    "course": row.get("course", ""),
                    "attended": att,
                    "conducted": cond,
                    "current_pct": pct,
                    "current_marks": int(row.get("marks") or 0),
                    "risk_level": risk,
                    "classes_needed_for_75": need_75,
                    "classes_needed_for_85": need_85,
                    "classes_needed_for_90": need_90,
                    "classes_needed_for_target": need_target,
                    "safe_skips_above_75": safe_skips_75,
                    "safe_skips_above_target": safe_skips_target,
                    "ai_recommendation": advice,
                }
            )

        # Target CGPA What-If Predictor
        curr_cgpa = erp.get("cgpa")
        summary = erp.get("result_summary") or {}
        earned_cr = float(summary.get("obtained_credits") or 0.0)
        if earned_cr <= 0 and erp.get("exam_results"):
            earned_cr = sum(float(r.get("credits") or 0) for r in erp["exam_results"])
        cum_pts = float(summary.get("cumulative_points") or 0.0)
        if cum_pts <= 0 and curr_cgpa is not None and earned_cr > 0:
            cum_pts = float(curr_cgpa) * earned_cr

        next_cr = float(
            upcoming_credits
            if upcoming_credits and upcoming_credits > 0
            else (summary.get("awaiting_credits") or 20.0)
        )
        tgt = max(5.0, min(10.0, float(target_cgpa)))

        if curr_cgpa is not None and earned_cr > 0:
            req_sgpa = round(((tgt * (earned_cr + next_cr)) - cum_pts) / max(1.0, next_cr), 2)
            max_possible_cgpa = round((cum_pts + 10.0 * next_cr) / (earned_cr + next_cr), 2)
        elif curr_cgpa is not None:
            # First semester / summary without credit breakdown
            earned_cr = 20.0
            cum_pts = float(curr_cgpa) * earned_cr
            req_sgpa = round(((tgt * (earned_cr + next_cr)) - cum_pts) / max(1.0, next_cr), 2)
            max_possible_cgpa = round((cum_pts + 10.0 * next_cr) / (earned_cr + next_cr), 2)
        else:
            req_sgpa = round(tgt, 2)
            max_possible_cgpa = 10.0

        feasible = req_sgpa <= 10.0
        clamped_req = max(0.0, min(10.0, req_sgpa))
        grade_plan = self._build_grade_mix_plan(clamped_req, next_cr)

        backlogs = sum(int(s.get("backlogs") or 0) for s in (erp.get("sgpa_history") or []))
        scholarship_safe = (curr_cgpa is not None and float(curr_cgpa) >= 8.0 and backlogs == 0)

        milestones = []
        for m_cgpa in (8.0, 8.5, 9.0, 9.5):
            if curr_cgpa is not None and earned_cr > 0:
                m_req = round(((m_cgpa * (earned_cr + next_cr)) - cum_pts) / max(1.0, next_cr), 2)
            else:
                m_req = m_cgpa
            milestones.append(
                {
                    "target_cgpa": m_cgpa,
                    "required_sgpa": max(0.0, m_req),
                    "achievable_this_term": m_req <= 10.0,
                }
            )

        return {
            "roll_no": erp["external_id"],
            "full_name": erp["full_name"],
            "live_synced_at": erp.get("live_synced_at"),
            "attendance_prediction": {
                "has_live_counts": has_live_counts,
                "target_pct": round(target_att * 100.0, 1),
                "critical_subjects_below_75": at_risk_count,
                "borderline_subjects_75_to_80": warning_count,
                "subjects": subject_forecasts,
            },
            "cgpa_prediction": {
                "current_cgpa": curr_cgpa,
                "earned_credits": round(earned_cr, 1),
                "upcoming_credits": round(next_cr, 1),
                "target_cgpa": tgt,
                "required_sgpa": max(0.0, req_sgpa),
                "max_possible_cgpa_next_term": max_possible_cgpa,
                "feasible_in_one_term": feasible,
                "recommended_grade_mix": grade_plan,
                "merit_scholarship_status": (
                    "ELIGIBLE & RETAINED (CGPA >= 8.0, 0 Backlogs)"
                    if scholarship_safe
                    else (
                        "SYNC KLERP TO VERIFY SCHOLARSHIP ELIGIBILITY"
                        if curr_cgpa is None
                        else "AT RISK — Maintain >= 8.0 CGPA with 0 Backlogs for Merit Scholarship renewal"
                    )
                ),
                "milestones": milestones,
            },
        }

    def _build_grade_mix_plan(self, req_sgpa: float, upcoming_credits: float) -> str:
        n_courses = max(3, round(upcoming_credits / 3.5))
        if req_sgpa <= 0:
            return "Target CGPA is already secured; maintain passing grades (P / B+ or above) with zero backlogs."
        if req_sgpa >= 9.6:
            return f"Aim for 'O' (10 GP) across nearly all {n_courses} upcoming courses."
        high_gp = min(10, math.ceil(req_sgpa))
        low_gp = max(6, high_gp - 1)
        gp_to_letter = {10: "O (10)", 9: "A+ (9)", 8: "A (8)", 7: "B+ (7)", 6: "B (6)"}
        frac_high = req_sgpa - low_gp
        n_high = min(n_courses, max(1, math.ceil(frac_high * n_courses)))
        n_low = max(0, n_courses - n_high)
        if n_low == 0:
            return f"Target at least {n_high} × {gp_to_letter.get(high_gp, 'A+')} grades."
        return (
            f"Recommended mix across ~{n_courses} upcoming courses: "
            f"{n_high} × {gp_to_letter.get(high_gp, 'A+')} and {n_low} × {gp_to_letter.get(low_gp, 'A')}."
        )

    # =========================================================================
    # SUITE 2: AI PLACEMENT, ATS RESUME & MOCK INTERVIEW COPILOT
    # =========================================================================
    def analyze_career_and_placements(self, tenant_id: str, profile: dict[str, Any]) -> dict[str, Any]:
        erp = self.erp_portal.get_or_create_student_erp(tenant_id, profile)
        cgpa = erp.get("cgpa")
        cgpa_num = float(cgpa) if cgpa is not None else 0.0
        results = erp.get("exam_results") or []
        backlogs = sum(int(s.get("backlogs") or 0) for s in (erp.get("sgpa_history") or []))
        dept_low = (erp.get("department") or "").lower()

        if cgpa is None:
            tier = "Sync KLERP CGPA to Unlock Verified Placement Tier"
        elif backlogs > 0:
            tier = "Clear Active Backlogs First (Mandatory for Campus Drives)"
        elif cgpa_num >= 8.5:
            tier = "Super Dream + Marquee Product Companies (CGPA >= 8.5, 0 Backlogs)"
        elif cgpa_num >= 7.5:
            tier = "Dream Product & Enterprise Tech Drives (CGPA >= 7.5, 0 Backlogs)"
        elif cgpa_num >= 6.5:
            tier = "Core IT, Services & Analyst Drives (CGPA >= 6.5)"
        else:
            tier = "Skill-First Startups & CRT Intensive Track (Boost CGPA >= 6.5)"

        strong_courses = [
            f"{r['course']} ({r['grade']})"
            for r in sorted(results, key=lambda x: float(x.get("grade_point") or 0), reverse=True)
            if float(r.get("grade_point") or 0) >= 8 and float(r.get("credits") or 0) > 0
        ][:6]

        track_recommendations: list[dict[str, Any]] = []
        for tr in CAREER_TRACKS:
            matched_courses = [
                r for r in results if any(kw in (r.get("course") or "").lower() for kw in tr["course_keywords"])
            ]
            avg_gp = (
                sum(float(r.get("grade_point") or 8) for r in matched_courses) / len(matched_courses)
                if matched_courses
                else (8.2 if any(kw in dept_low for kw in tr["course_keywords"]) else 7.4)
            )
            cgpa_factor = min(1.0, (cgpa_num / tr["min_cgpa"])) if cgpa is not None else 0.82
            fit_score = min(99, max(45, round((avg_gp * 6.5 + 35) * cgpa_factor)))
            missing_skills = [
                sk
                for sk in tr["core_skills"]
                if not any(sk.split()[0].lower() in (r.get("course") or "").lower() for r in matched_courses)
            ][:3]
            track_recommendations.append(
                {
                    "track_id": tr["id"],
                    "title": tr["title"],
                    "fit_score": fit_score,
                    "meets_cgpa_cutoff": cgpa is None or cgpa_num >= tr["min_cgpa"],
                    "min_cgpa": tr["min_cgpa"],
                    "evidence_courses": [f"{r['code']} ({r['grade']})" for r in matched_courses[:4]],
                    "skill_gaps_to_close": missing_skills or ["System Design Mock Practice", "Timed DSA Contests"],
                }
            )
        track_recommendations.sort(key=lambda x: x["fit_score"], reverse=True)

        recent_interviews = list(
            self._interviews.find({"tenant_id": tenant_id, "external_id": erp["external_id"]})
            .sort("created_at", -1)
            .limit(5)
        )
        for iv in recent_interviews:
            iv.pop("_id", None)

        return {
            "roll_no": erp["external_id"],
            "full_name": erp["full_name"],
            "department": erp["department"],
            "cgpa": cgpa,
            "active_backlogs": backlogs,
            "placement_tier": tier,
            "top_academic_strengths": strong_courses,
            "recommended_tracks": track_recommendations,
            "ats_resume_markdown": self.generate_ats_resume(erp, track_recommendations[0]),
            "recent_mock_interviews": recent_interviews,
        }

    def generate_ats_resume(self, erp: dict[str, Any], top_track: dict[str, Any]) -> str:
        name = erp.get("full_name") or erp["external_id"]
        roll = erp["external_id"]
        dept = erp.get("department") or "Engineering"
        yr = erp.get("academic_year") or "2026-27"
        email = f"{roll}@kluniversity.in"
        cgpa_str = f"{erp['cgpa']} / 10.0" if erp.get("cgpa") is not None else "In Progress (Sync via KLERP)"
        results = [r for r in (erp.get("exam_results") or []) if float(r.get("credits") or 0) > 0]
        top_courses = ", ".join(
            f"{r['course'].title()} ({r['grade']})"
            for r in sorted(results, key=lambda x: float(x.get("grade_point") or 0), reverse=True)[:5]
        ) or "Data Structures & Algorithms, Database Systems, Operating Systems, Cloud & AI Engineering"

        track_obj = next((t for t in CAREER_TRACKS if t["id"] == top_track["track_id"]), CAREER_TRACKS[0])
        skills_line = " · ".join(track_obj["core_skills"])

        return "\n".join(
            [
                f"# {name.upper()}",
                f"**University ID:** {roll} | **Email:** {email} | **Programme:** {dept} ({yr})",
                "",
                "## TARGET ROLE",
                f"**{top_track['title']}** (AI Readiness Fit: {top_track['fit_score']}%)",
                "",
                "## EDUCATION",
                f"- **KL University (Deemed to be University)** — *{dept}*",
                f"  - **Cumulative CGPA:** {cgpa_str} | **Section:** {erp.get('section', 'S1')}",
                f"  - **Key Coursework:** {top_courses}",
                "",
                "## TECHNICAL SKILLS",
                f"- **Core Stack:** {skills_line}",
                "- **Tools & Platforms:** Python, FastAPI, MongoDB, Git, Docker, AWS Cloud, Linux",
                "",
                "## ACADEMIC & PLATFORM PROJECTS",
                "- **Multi-University Campus AI ERP Assistant Platform:** Built a multi-tenant RAG + real-time ERP synchronization assistant with MongoDB persistence, predictive analytics, and cloud IaC.",
                "- **Data-Driven Problem Solving:** Completed university coding practicums and algorithmic coursework with zero academic backlogs.",
            ]
        )

    def get_mock_interview_question(self, track_id: str = "sde", index: int = 0) -> dict[str, Any]:
        bank = MOCK_INTERVIEW_BANK.get(track_id) or MOCK_INTERVIEW_BANK["sde"]
        item = bank[index % len(bank)]
        return {
            "track_id": track_id if track_id in MOCK_INTERVIEW_BANK else "sde",
            "qid": item["qid"],
            "question": item["question"],
            "total_in_track": len(bank),
        }

    def evaluate_mock_interview(
        self,
        *,
        tenant_id: str,
        profile: dict[str, Any],
        qid: str,
        answer_text: str,
    ) -> dict[str, Any]:
        found = None
        found_track = "sde"
        for tid_k, qs in MOCK_INTERVIEW_BANK.items():
            for q in qs:
                if q["qid"] == qid:
                    found = q
                    found_track = tid_k
                    break
        if not found:
            found = MOCK_INTERVIEW_BANK["sde"][0]

        ans_low = (answer_text or "").strip().lower()
        words = re.findall(r"[a-z0-9()+\-]+", ans_low)
        matched = [kw for kw in found["rubric_keywords"] if kw in ans_low]
        missed = [kw for kw in found["rubric_keywords"] if kw not in ans_low]

        kw_score = (len(matched) / max(1, len(found["rubric_keywords"]))) * 60.0
        depth_score = min(25.0, (len(words) / 55.0) * 25.0)
        structure_bonus = 15.0 if any(w in ans_low for w in ("first", "because", "trade-off", "complexity", "example", "for instance", "step")) else 6.0
        total_score = min(100, max(10, round(kw_score + depth_score + structure_bonus)))

        verdict = (
            "Strong Hire — Clear architecture & technical depth"
            if total_score >= 80
            else ("On Track — Good foundation; add concrete metrics & edge cases" if total_score >= 55 else "Needs Practice — Cover core mechanisms & trade-offs below")
        )
        record = {
            "interview_id": f"IV-{secrets.token_hex(3).upper()}",
            "tenant_id": tenant_id,
            "external_id": str(profile["external_id"]),
            "track_id": found_track,
            "qid": found["qid"],
            "question": found["question"],
            "candidate_answer": answer_text[:2000],
            "score": total_score,
            "verdict": verdict,
            "matched_concepts": matched,
            "missing_concepts": missed[:5],
            "model_answer": found["model_answer"],
            "created_at": utc_iso(),
        }
        self._interviews.insert_one(dict(record))
        self.db._persist_local_snapshot()
        record.pop("_id", None)
        return record

    # =========================================================================
    # SUITE 3: MULTIMODAL DOCUMENT / CIRCULAR AI -> FLASHCARDS & PRACTICE QUIZ
    # =========================================================================
    def build_study_pack_from_document(
        self,
        *,
        tenant_id: str,
        profile: dict[str, Any],
        title: str,
        filename: str = "",
        raw_text: str = "",
        base64_data: str = "",
    ) -> dict[str, Any]:
        text = extract_text_from_upload(filename, raw_text=raw_text, base64_data=base64_data)
        if len(text) < 30:
            raise ValueError("Document text is too short to analyze. Paste a circular, syllabus, or lecture notes (>= 30 chars).")

        sentences = [
            s.strip()
            for s in re.split(r"(?<=[.!?])\s+|\n+", text)
            if len(s.strip()) >= 25
        ]
        if not sentences:
            sentences = [text[:300]]

        # Extract dates, deadlines, fee amounts, percentages & course codes
        dates = list(
            dict.fromkeys(
                re.findall(
                    r"\b(?:\d{1,2}[\-/ ]\w{3,9}[\-/ ]20\d{2}|20\d{2}-\d{2}-\d{2}|\w{3,9}\s+\d{1,2},?\s+20\d{2})\b",
                    text,
                )
            )
        )[:6]
        amounts = list(dict.fromkeys(re.findall(r"(?:Rs\.?|INR|₹)\s*[\d,]+(?:\.\d{1,2})?", text, re.I)))[:6]
        courses = list(dict.fromkeys(re.findall(r"\b2[0-9][A-Z]{2}[0-9]{4}[A-Z]?\b", text)))[:8]
        percentages = list(dict.fromkeys(re.findall(r"\b\d{1,3}(?:\.\d+)?%", text)))[:6]

        # Word-frequency salience ranking for top summary bullets
        stop = {"the", "and", "for", "with", "that", "this", "from", "are", "will", "must", "have", "been", "into", "your", "all"}
        words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", text) if w.lower() not in stop]
        freq = Counter(words)
        top_terms = [w for w, _ in freq.most_common(12)]

        scored_sents = sorted(
            sentences,
            key=lambda s: sum(freq.get(w.lower(), 0) for w in re.findall(r"[A-Za-z]{4,}", s)),
            reverse=True,
        )
        summary_bullets = scored_sents[:4]

        # Generate flashcards
        flashcards: list[dict[str, str]] = []
        for idx, sent in enumerate(scored_sents[:6], start=1):
            focus_term = next((t for t in top_terms if t in sent.lower()), f"Key Concept #{idx}")
            flashcards.append(
                {
                    "front": f"What does this document specify regarding '{focus_term.title()}'?",
                    "back": sent[:260],
                }
            )

        # Generate interactive 4-option MCQ practice quiz
        distractor_pool = top_terms + ["optional audit", "zero requirement", "external archive", "unscheduled review"]
        quiz: list[dict[str, Any]] = []
        for idx, sent in enumerate(scored_sents[:5]):
            candidates = [w for w in re.findall(r"[A-Za-z0-9%₹.,\-]{4,}", sent) if w.lower() not in stop]
            answer_tok = candidates[len(candidates) // 2] if candidates else top_terms[0]
            blanked = re.sub(re.escape(answer_tok), "________", sent, count=1)
            wrong = [d for d in distractor_pool if d.lower() != answer_tok.lower()][:3]
            while len(wrong) < 3:
                wrong.append(f"Option-{len(wrong) + 1}")
            opts = wrong[:3] + [answer_tok]
            # Deterministic shuffle based on index
            rot = idx % 4
            opts = opts[rot:] + opts[:rot]
            correct_idx = opts.index(answer_tok)
            quiz.append(
                {
                    "q_no": idx + 1,
                    "question": f"Complete the key statement from '{title}': {blanked[:240]}",
                    "options": opts,
                    "correct_index": correct_idx,
                    "explanation": sent[:260],
                }
            )

        pack = {
            "pack_id": f"PACK-{secrets.token_hex(3).upper()}",
            "tenant_id": tenant_id,
            "external_id": str(profile["external_id"]),
            "title": title.strip() or filename or "Campus Study & Circular Pack",
            "char_count": len(text),
            "extracted_highlights": {
                "deadlines_and_dates": dates,
                "fee_amounts": amounts,
                "course_codes": courses,
                "percentages_and_thresholds": percentages,
                "key_topics": top_terms[:8],
            },
            "executive_summary": summary_bullets,
            "flashcards": flashcards,
            "quiz": quiz,
            "created_at": utc_iso(),
        }
        self._study_packs.insert_one(dict(pack))
        self.db._persist_local_snapshot()
        pack.pop("_id", None)
        return pack

    def list_study_packs(self, tenant_id: str, external_id: str) -> list[dict[str, Any]]:
        docs = list(
            self._study_packs.find({"tenant_id": tenant_id, "external_id": str(external_id)})
            .sort("created_at", -1)
            .limit(10)
        )
        for d in docs:
            d.pop("_id", None)
        return docs

    # =========================================================================
    # SUITE 4: AGENTIC ERP WORKFLOWS & SMART DAILY BRIEFING
    # =========================================================================
    def build_daily_briefing(self, tenant_id: str, profile: dict[str, Any]) -> dict[str, Any]:
        erp = self.erp_portal.get_or_create_student_erp(tenant_id, profile)
        weekday = dt.datetime.now().strftime("%A")
        tt = erp.get("timetable") or []
        today_row = next((r for r in tt if str(r.get("day", "")).lower().startswith(weekday[:3].lower())), None)
        if today_row:
            schedule_msg = f"{today_row['day']}: {today_row.get('slot1', '—')} · {today_row.get('slot2', '—')} · {today_row.get('slot3', '—')}"
        else:
            schedule_msg = f"{weekday}: Self-study & open project lab hours (no scheduled lecture block)."

        att_preds = self.analyze_academic_predictions(tenant_id, profile)["attendance_prediction"]
        crit = [s for s in att_preds["subjects"] if s["risk_level"] == "CRITICAL_DETENTION_RISK"]
        warn = [s for s in att_preds["subjects"] if s["risk_level"] == "WARNING_BORDERLINE"]
        if not att_preds["has_live_counts"]:
            att_msg = f"Click '⚡ Sync Live ERP' to pull Roll No {erp['external_id']}'s live KLERP attendance counts."
        elif crit:
            att_msg = "URGENT Detention Risk (<75%): " + ", ".join(
                f"{s['code']} ({s['current_pct']}%, attend next {s['classes_needed_for_75']})" for s in crit
            )
        elif warn:
            att_msg = "Borderline Attendance (75-80%): " + ", ".join(f"{s['code']} ({s['current_pct']}%)" for s in warn)
        else:
            att_msg = "All synced courses are >= 80% attendance (Eligible with zero detention risk)."

        pending_fees = [f for f in (erp.get("fee_items") or []) if f.get("status") == "PENDING"]
        pending_sum = sum(int(f.get("due_inr") or 0) for f in pending_fees)
        fee_msg = (
            f"Pending compulsory fee dues: Rs {pending_sum:,} across {len(pending_fees)} item(s)."
            if pending_sum > 0
            else "All compulsory semester & exam fees are PAID in full."
        )

        tickets = self.list_student_tickets(tenant_id, erp["external_id"])
        return {
            "roll_no": erp["external_id"],
            "full_name": erp["full_name"],
            "weekday": weekday,
            "live_synced_at": erp.get("live_synced_at"),
            "bullets": [
                {"category": "schedule", "title": "Today's Class & Lab Schedule", "detail": schedule_msg},
                {"category": "attendance", "title": "Predictive Attendance Watch", "detail": att_msg},
                {"category": "fees", "title": "Fee & Exam Ledger Alert", "detail": fee_msg},
            ],
            "recent_tickets": tickets[:5],
        }

    def execute_agentic_action(
        self,
        *,
        tenant_id: str,
        profile: dict[str, Any],
        action_type: str,
        category: str = "Academic / Counselling",
        reason: str = "",
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        erp = self.erp_portal.get_or_create_student_erp(tenant_id, profile)
        roll = erp["external_id"]
        name = erp["full_name"]
        dept = erp["department"]
        sec = erp.get("section") or "S1"
        counsellor = erp.get("counsellor") or f"Faculty Counsellor ({dept})"
        now = utc_iso()

        if action_type == "draft_counsellor_letter":
            low_subjs = [
                f"{a['code']} ({a['course']}: {a['pct']}%)"
                for a in (erp.get("attendance") or [])
                if float(a.get("conducted") or 0) > 0 and float(a.get("pct") or 0) < 80.0
            ]
            subj_line = ", ".join(low_subjs) if low_subjs else "registered current-semester courses"
            clean_reason = reason.strip() or "documented medical / official academic representation"
            letter = "\n".join(
                [
                    f"Date: {now[:10]}",
                    f"To: {counsellor}",
                    f"Department of {dept}",
                    "",
                    f"Subject: Request for Attendance Condonation / Leave Consideration — Roll No {roll}",
                    "",
                    "Respected Sir / Madam,",
                    f"I, {name} (University ID: {roll}, Section: {sec}, {erp.get('academic_year', '2026-27')}), "
                    f"respectfully submit this representation regarding {clean_reason}.",
                    f"Affected Course(s): {subj_line}.",
                    "I request your kind review and approval in the ERP Counselling & Attendance portal. "
                    "Supporting documents are ready for verification.",
                    "",
                    "Yours sincerely,",
                    f"{name}",
                    f"Roll No: {roll} | {dept}",
                ]
            )
            ticket_doc = {
                "ticket_id": f"TKT-{secrets.token_hex(3).upper()}",
                "tenant_id": tenant_id,
                "external_id": roll,
                "student_name": name,
                "action_type": "counsellor_letter",
                "category": "Attendance / Counsellor Representation",
                "summary": f"Counsellor representation ({clean_reason[:80]})",
                "draft_document": letter,
                "assigned_to": counsellor,
                "status": "SUBMITTED_TO_COUNSELLOR",
                "created_at": now,
            }
            self._tickets.insert_one(dict(ticket_doc))
            self.db.log_event(
                "agentic_counsellor_letter",
                f"Submitted counsellor letter {ticket_doc['ticket_id']} for {roll}",
                tenant_id=tenant_id,
                actor_id=roll,
                actor_role="student",
            )
            self.db._persist_local_snapshot()
            ticket_doc.pop("_id", None)
            return {"status": "COMPLETED", "ticket": ticket_doc, "letter": letter}

        if action_type == "raise_support_ticket":
            desc = reason.strip() or f"Assistance requested regarding {category}"
            ticket_doc = {
                "ticket_id": f"TKT-{secrets.token_hex(3).upper()}",
                "tenant_id": tenant_id,
                "external_id": roll,
                "student_name": name,
                "action_type": "support_ticket",
                "category": category,
                "summary": desc[:300],
                "draft_document": "",
                "assigned_to": f"{category} Helpdesk",
                "status": "OPEN",
                "created_at": now,
            }
            self._tickets.insert_one(dict(ticket_doc))
            self.db.log_event(
                "agentic_support_ticket",
                f"Ticket {ticket_doc['ticket_id']} ({category}): {desc[:120]}",
                tenant_id=tenant_id,
                actor_id=roll,
                actor_role="student",
            )
            self.db._persist_local_snapshot()
            ticket_doc.pop("_id", None)
            return {"status": "COMPLETED", "ticket": ticket_doc}

        raise ValueError(f"Unsupported agentic action_type '{action_type}'")

    def list_student_tickets(self, tenant_id: str, external_id: str) -> list[dict[str, Any]]:
        docs = list(
            self._tickets.find({"tenant_id": tenant_id, "external_id": str(external_id)})
            .sort("created_at", -1)
            .limit(15)
        )
        for d in docs:
            d.pop("_id", None)
        return docs

    def try_handle_agentic_or_predictive_chat(
        self,
        tenant_id: str,
        profile: dict[str, Any],
        question: str,
    ) -> dict[str, Any] | None:
        """Intercept predictive / career / agentic natural-language queries in chat!"""
        q = question.strip()
        low = q.lower()

        # 1. Predictive Attendance Calculator in Chat
        if re.search(r"\b(how\s+many\s+classes|bunk|skip|miss\s+class|reach\s+75|reach\s+85|reach\s+90|detention\s+risk)\b", low):
            pred = self.analyze_academic_predictions(tenant_id, profile)["attendance_prediction"]
            if not pred["has_live_counts"]:
                return {
                    "answer": (
                        f"Predictive Attendance Calculator ({profile['external_id']}): Live KLERP class counts haven't been synced yet. "
                        f"Click '⚡ Sync Live ERP' on your ID card to pull your real conducted/attended classes and calculate exact safe skips!"
                    ),
                    "ai_skill": "predictive_attendance",
                    "erp_module": "attendance",
                }
            lines = [f"Predictive Attendance Analysis for {profile['full_name']} ({profile['external_id']}):"]
            for s in pred["subjects"]:
                lines.append(f"• {s['code']} ({s['current_pct']}% = {s['attended']}/{s['conducted']}): {s['ai_recommendation']}")
            return {
                "answer": "\n".join(lines),
                "ai_skill": "predictive_attendance",
                "erp_module": "attendance",
            }

        # 2. Target CGPA What-If Predictor in Chat
        m_cgpa = re.search(r"\b(?:target|reach|get|achieve|need\s+for)\b.*?\b([789](?:\.\d{1,2})?|10(?:\.0)?)\s*(?:cgpa)?\b", low)
        if ("sgpa" in low and ("need" in low or "target" in low or "reach" in low)) or (m_cgpa and "cgpa" in low):
            tgt = float(m_cgpa.group(1)) if m_cgpa else 9.0
            cp = self.analyze_academic_predictions(tenant_id, profile, target_cgpa=tgt)["cgpa_prediction"]
            feas_note = (
                "Achievable this term!"
                if cp["feasible_in_one_term"]
                else f"Max reachable next term is {cp['max_possible_cgpa_next_term']}; plan across 2 terms"
            )
            return {
                "answer": (
                    f"AI Target CGPA Planner for {profile['full_name']} ({profile['external_id']}): "
                    f"Current CGPA = {cp['current_cgpa'] if cp['current_cgpa'] is not None else 'Unsynced'} "
                    f"({cp['earned_credits']} earned credits). To reach {cp['target_cgpa']} CGPA over your next "
                    f"{cp['upcoming_credits']} credits, you need an SGPA of {cp['required_sgpa']} "
                    f"({feas_note}). "
                    f"{cp['recommended_grade_mix']} [{cp['merit_scholarship_status']}]"
                ),
                "ai_skill": "predictive_cgpa",
                "erp_module": "cgpa",
            }

        # 3. Career / Placement Eligibility Matcher in Chat
        if re.search(r"\b(am\s+i\s+eligible\s+for\s+placement|career\s+match|which\s+role|placement\s+tier|resume)\b", low):
            car = self.analyze_career_and_placements(tenant_id, profile)
            top = car["recommended_tracks"][0]
            return {
                "answer": (
                    f"AI Career & Placement Copilot for {profile['full_name']} ({profile['external_id']}): "
                    f"Tier = {car['placement_tier']}. Top Matched Role = {top['title']} ({top['fit_score']}% fit). "
                    f"Next skill gaps to close: {', '.join(top['skill_gaps_to_close'])}. "
                    f"Open the '✨ AI Copilot Hub' tab above to download your auto-built ATS Resume and take an AI Mock Interview!"
                ),
                "ai_skill": "career_copilot",
                "erp_module": "placements",
            }

        # 4. Agentic Counsellor Letter Drafter in Chat
        if re.search(r"\b(draft|write|generate)\b.*\b(letter|condonation|medical\s+leave|leave\s+application|counsellor)\b", low):
            res = self.execute_agentic_action(
                tenant_id=tenant_id,
                profile=profile,
                action_type="draft_counsellor_letter",
                reason=q,
            )
            tkt = res["ticket"]
            return {
                "answer": f"✓ Agentic Workflow Executed ({tkt['ticket_id']} submitted to {tkt['assigned_to']}):\n\n{res['letter']}",
                "ai_skill": "agentic_counsellor_letter",
                "erp_module": "counselling",
                "agentic_ticket": tkt,
            }

        # 5. Agentic Support Ticket Creation in Chat
        if re.search(r"\b(raise|create|file|open)\b.*\b(ticket|complaint|issue|grievance)\b", low):
            cat = (
                "Hostel & Wi-Fi"
                if "hostel" in low or "wifi" in low or "wi-fi" in low
                else ("Fee & Accounts" if "fee" in low else ("Exam Section" if "exam" in low or "hall" in low else "Campus IT / ERP"))
            )
            res = self.execute_agentic_action(
                tenant_id=tenant_id,
                profile=profile,
                action_type="raise_support_ticket",
                category=cat,
                reason=q,
            )
            tkt = res["ticket"]
            return {
                "answer": (
                    f"✓ Support Ticket {tkt['ticket_id']} created & routed to {tkt['assigned_to']} "
                    f"(Status: {tkt['status']}). Summary: {tkt['summary']}"
                ),
                "ai_skill": "agentic_support_ticket",
                "erp_module": "counselling",
                "agentic_ticket": tkt,
            }

        # 6. Agentic Fee Payment Proposal in Chat ("pay my exam fee" / "pay tuition fee")
        if re.search(r"\bpay\b.*\b(exam\s*fee|tuition\s*fee|hostel\s*fee|my\s+fee)\b", low):
            erp = self.erp_portal.get_or_create_student_erp(tenant_id, profile)
            pending = [f for f in (erp.get("fee_items") or []) if int(f.get("due_inr") or 0) > 0 and f.get("status") != "PAID"]
            chosen = None
            if "exam" in low:
                chosen = next((f for f in pending if "exam" in f["category"].lower()), None)
            elif "hostel" in low:
                chosen = next((f for f in pending if "hostel" in f["category"].lower()), None)
            elif "tuition" in low:
                chosen = next((f for f in pending if "tuition" in f["category"].lower()), None)
            if not chosen and pending:
                chosen = pending[0]
            if chosen:
                return {
                    "answer": (
                        f"Agentic Fee Payment Ready ({profile['external_id']}): Found unpaid item "
                        f"'{chosen['category']}' for Rs {int(chosen['due_inr']):,}. "
                        f"Click 'Confirm & Pay Rs {int(chosen['due_inr']):,} Now' below to complete payment & generate your MongoDB receipt!"
                    ),
                    "ai_skill": "agentic_fee_proposal",
                    "erp_module": "fee_payments",
                    "agentic_fee_proposal": chosen,
                }

        return None

    # =========================================================================
    # SUITE 5: ADMIN AI ANALYTICS, KNOWLEDGE-GAP DETECTOR & SENTIMENT MONITOR
    # =========================================================================
    def analyze_admin_intelligence(self, tenant_id: str | None = None) -> dict[str, Any]:
        q_filter: dict[str, Any] = {}
        if tenant_id:
            q_filter["tenant_id"] = tenant_id

        history_docs = list(self.db._db["chat_history"].find(q_filter).sort("id", -1).limit(300))
        # Pair user questions with the assistant response right after them
        ordered = list(reversed(history_docs))
        knowledge_gaps: dict[str, dict[str, Any]] = {}
        intent_counts: Counter[str] = Counter()
        sentiment_counts = {"urgent_grievance": 0, "action_request": 0, "positive": 0, "informational": 0}
        urgent_alerts: list[dict[str, Any]] = []

        urgent_words = ("error", "failed", "not working", "detention", "urgent", "blocked", "wrong", "missing", "fine", "penalty", "complaint", "issue")
        pos_words = ("thank", "great", "awesome", "helpful", "good", "resolved")
        action_words = ("pay", "open", "redirect", "draft", "ticket", "register", "download")

        last_user_q: dict[str, Any] | None = None
        for entry in ordered:
            if entry.get("role") == "user":
                last_user_q = entry
                txt_low = str(entry.get("content") or "").lower()
                if any(w in txt_low for w in urgent_words):
                    sentiment_counts["urgent_grievance"] += 1
                    urgent_alerts.append(
                        {
                            "tenant_id": entry.get("tenant_id", "klu"),
                            "student_id": entry.get("user_external_id", ""),
                            "question": entry.get("content", ""),
                            "created_at": entry.get("created_at", ""),
                        }
                    )
                elif any(w in txt_low for w in pos_words):
                    sentiment_counts["positive"] += 1
                elif any(w in txt_low for w in action_words):
                    sentiment_counts["action_request"] += 1
                else:
                    sentiment_counts["informational"] += 1
            elif entry.get("role") == "assistant" and last_user_q is not None:
                intent = str(entry.get("intent") or "general")
                intent_counts[intent] += 1
                is_ungrounded = not bool(entry.get("grounded", 1)) or "don't have verified" in str(entry.get("content", "")).lower()
                if is_ungrounded:
                    raw_q = str(last_user_q.get("content") or "").strip()
                    norm_key = re.sub(r"[^a-z0-9 ]+", "", raw_q.lower()).strip()[:80]
                    if norm_key:
                        gap = knowledge_gaps.setdefault(
                            norm_key,
                            {
                                "tenant_id": last_user_q.get("tenant_id", tenant_id or "klu"),
                                "sample_question": raw_q,
                                "suggested_category": intent if intent not in {"", "out_of_scope"} else "academics",
                                "occurrences": 0,
                                "last_asked_at": entry.get("created_at", ""),
                                "draft_answer": (
                                    f"Official {last_user_q.get('tenant_id', 'University').upper()} Circular Update: "
                                    f"Regarding '{raw_q}', please refer to the authorized ERP portal module or contact the departmental helpdesk for verified schedule details."
                                ),
                            },
                        )
                        gap["occurrences"] += 1
                        gap["last_asked_at"] = entry.get("created_at", "")
                last_user_q = None

        tkt_filter: dict[str, Any] = {"tenant_id": tenant_id} if tenant_id else {}
        open_tickets = list(self._tickets.find(tkt_filter).sort("created_at", -1).limit(20))
        for t in open_tickets:
            t.pop("_id", None)

        gap_list = sorted(knowledge_gaps.values(), key=lambda x: x["occurrences"], reverse=True)[:12]
        total_user_msgs = max(1, sum(sentiment_counts.values()))
        grievance_ratio = round((sentiment_counts["urgent_grievance"] / total_user_msgs) * 100.0, 1)

        return {
            "scope_tenant_id": tenant_id or "all_tenants",
            "total_analyzed_queries": sum(sentiment_counts.values()),
            "knowledge_gaps_detected": len(gap_list),
            "knowledge_gaps": gap_list,
            "sentiment_breakdown": sentiment_counts,
            "grievance_spike_pct": grievance_ratio,
            "anomaly_status": "SPIKE_DETECTED" if grievance_ratio >= 25.0 and sentiment_counts["urgent_grievance"] >= 3 else "NORMAL",
            "top_trending_intents": [{"intent": k, "count": v} for k, v in intent_counts.most_common(8)],
            "recent_urgent_queries": list(reversed(urgent_alerts))[:8],
            "agentic_support_tickets": open_tickets,
        }
