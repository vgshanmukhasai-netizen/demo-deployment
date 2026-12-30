"""End-to-end verification of the Multi-University AI ERP Assistant Platform.

Can be executed either via ``pytest`` (when installed) or directly with Python:
    python app/scripts/verify_platform.py
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path


def _http_json(base_url: str, method: str, path: str, body: dict | None = None, token: str = "", extra_headers: dict | None = None) -> tuple[int, dict]:
    headers = {"Accept": "application/json"}
    data = None
    if body is not None:
        raw = json.dumps(body).encode("utf-8")
        data = raw
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if extra_headers:
        headers.update(extra_headers)

    req = urllib.request.Request(base_url + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8")
        try:
            parsed = json.loads(payload)
        except Exception:
            parsed = {"raw": payload}
        return exc.code, parsed


def run_all_platform_checks() -> dict:
    import sys
    import uvicorn

    repo_root = Path(__file__).resolve().parents[2]
    app_dir = repo_root / "app"
    if str(app_dir) not in sys.path:
        sys.path.insert(0, str(app_dir))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        os.environ["INDEX_DIR"] = str(tmp_path / "klu_index")
        os.environ["PLATFORM_DB_PATH"] = str(tmp_path / "platform.db")
        os.environ["TENANTS_ROOT_DIR"] = str(tmp_path / "tenants")
        os.environ["EMBEDDINGS_PROVIDER"] = "tfidf"
        os.environ["LLM_PROVIDER"] = "extractive"
        os.environ["CAMPUS_AI_SSO_SECRET"] = "test-sso-secret-key-2026"
        os.environ["CAMPUS_AI_WEBHOOK_SECRET"] = "test-webhook-secret-2026"
        os.environ["CAMPUS_AI_SUPER_ADMIN_PASSWORD"] = "TestSuper@2026"
        os.environ["CAMPUS_AI_KLU_ADMIN_PASSWORD"] = "TestKluAdmin@2026"

        from campus_ai.api import app
        from campus_ai.platform_db import create_sso_assertion

        port = 18765
        config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()

        base = f"http://127.0.0.1:{port}"
        for _ in range(60):
            if not thread.is_alive():
                raise RuntimeError("Server thread exited prematurely during startup")
            try:
                st, h = _http_json(base, "GET", "/health")
                if st == 200:
                    break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("Server failed to start within timeout")

        try:
            results = {}

            # 1. Landing HTML & Multi-University Directory
            with urllib.request.urlopen(base + "/", timeout=10) as html_resp:
                html = html_resp.read().decode("utf-8")
                assert "CAMPUS AI" in html
                assert "One Intelligent Platform. Every Campus. Every Service." in html
                assert html_resp.headers["X-Frame-Options"] == "DENY"
            st, unis = _http_json(base, "GET", "/api/universities")
            assert st == 200
            assert any(u["tenant_id"] == "klu" and u["erp_available"] for u in unis["universities"])
            results["landing_and_directory"] = "PASS"

            # 2. Security: Direct ERP login rejected with official redirect (no password stored)
            st, redir = _http_json(
                base,
                "POST",
                "/api/auth/klu/login",
                {"username": "2520030341", "password": "any", "auth_channel": "erp_direct"},
            )
            assert st == 409
            assert redir["detail"]["redirect_required"] is True
            assert "newerp.kluniversity.in" in redir["detail"]["official_erp_url"]

            # 3. Security: Fake/invalid credentials rejected (401 / 400)
            st, _ = _http_json(
                base,
                "POST",
                "/api/auth/klu/login",
                {
                    "username": "2520030341",
                    "password": "wrong-password",
                    "challenge_id": "invalid",
                    "verification_code": "000000",
                    "auth_channel": "authorized_directory",
                },
            )
            assert st in (400, 401)
            results["auth_security_guards"] = "PASS"

            # 4. Authorized SSO Assertion Login -> Personalized Student Dashboard
            klu_student_assertion = create_sso_assertion(
                {
                    "tenant_id": "klu",
                    "external_id": "2520030341",
                    "full_name": "VG Shanmukhasai",
                    "department": "Computer Science and Engineering",
                    "academic_year": "2026-27 (B.Tech II Year)",
                    "section": "CSE-S1",
                    "role": "student",
                    "exp": time.time() + 600,
                },
                "test-sso-secret-key-2026",
            )
            st, klu_login = _http_json(base, "POST", "/api/auth/klu/sso-callback", {"assertion": klu_student_assertion})
            assert st == 200, klu_login
            klu_student_token = klu_login["token"]

            # Tampered SSO token must be rejected
            st, _ = _http_json(base, "POST", "/api/auth/klu/sso-callback", {"assertion": klu_student_assertion + "tamper"})
            assert st == 401

            st, dash = _http_json(base, "GET", "/api/tenants/klu/dashboard", token=klu_student_token)
            assert st == 200
            assert dash["welcome_banner"] == "Welcome to KL University Campus AI"
            assert dash["student"]["full_name"] == "VG Shanmukhasai"
            assert dash["student"]["external_id"] == "2520030341"
            assert len(dash["services"]) == 10
            svc_by_id = {sv["id"]: sv for sv in dash["services"]}
            assert "my_fee_orders" in svc_by_id["fees"]["erp_url"]
            assert "indexstudentindisearch" in svc_by_id["timetable"]["erp_url"]
            assert "searchgetinput" in svc_by_id["attendance"]["erp_url"]
            assert "semendresult" in svc_by_id["examination"]["erp_url"]
            assert "my_circulation_history" in svc_by_id["library"]["erp_url"]
            assert "index_mychoices" in svc_by_id["placements"]["erp_url"]
            assert "studentcourseregistration" in svc_by_id["academics"]["erp_url"]
            assert "counselling_diary_stuview" in svc_by_id["student_services"]["erp_url"]
            assert len(svc_by_id["examination"]["erp_quick_links"]) >= 5

            st, chat_klu = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "What is the B.Tech CSE fee per semester at Vijayawada?"},
                token=klu_student_token,
            )
            assert st == 200
            assert "1,47,500" in chat_klu["answer"]
            assert chat_klu["tenant_id"] == "klu"
            assert "my_fee_orders" in chat_klu["erp_direct_url"]

            # 4b. Single Sign-On (SSO) into Integrated ERP Portal + AI-to-ERP Redirect + Live Fee Payment
            st, erp_fee_view = _http_json(
                base,
                "GET",
                "/api/tenants/klu/erp/portal?module=fee_payments",
                token=klu_student_token,
            )
            assert st == 200, erp_fee_view
            assert erp_fee_view["erp_sso_authenticated"] is True
            assert erp_fee_view["active_module"] == "fee_payments"
            assert "my_fee_orders" in erp_fee_view["active_module_url"]
            assert erp_fee_view["sso_handoff_token"]
            assert any(
                item["item_id"] == "FEE-TUITION-ODD-2026" and item["due_inr"] == 147500
                for item in erp_fee_view["erp"]["fee_items"]
            )

            # Asking AI Assistant to open fee payments triggers automatic SSO ERP redirect metadata
            st, chat_erp_redir = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "open fee payments in erp"},
                token=klu_student_token,
            )
            assert st == 200, chat_erp_redir
            assert chat_erp_redir["auto_redirect_erp"] is True
            assert chat_erp_redir["erp_redirect_module"] == "fee_payments"
            assert "my_fee_orders" in chat_erp_redir["erp_direct_url"]

            # Pay tuition fee directly inside SSO ERP Portal and verify MongoDB receipt
            st, pay_res = _http_json(
                base,
                "POST",
                "/api/tenants/klu/erp/pay-fee",
                {"item_id": "FEE-TUITION-ODD-2026", "payment_method": "UPI"},
                token=klu_student_token,
            )
            assert st == 200, pay_res
            assert pay_res["status"] == "SUCCESS"
            assert pay_res["receipt"]["amount_inr"] == 147500
            paid_item = next(
                i for i in pay_res["erp"]["fee_items"] if i["item_id"] == "FEE-TUITION-ODD-2026"
            )
            assert paid_item["due_inr"] == 0 and paid_item["status"] == "PAID"

            # 4c. Multi-Roll-Number Real-Time Login, Roll-Mismatch Guard & Live ERP Sync
            st, ch2 = _http_json(base, "GET", "/api/auth/challenge")
            assert st == 200
            st, login_r2 = _http_json(
                base,
                "POST",
                "/api/auth/klu/login",
                {
                    "username": "2400040118",
                    "password": "RohanEcePassword#2026",
                    "challenge_id": ch2["challenge_id"],
                    "verification_code": ch2["display_code"],
                    "auth_channel": "authorized_directory",
                },
            )
            assert st == 200, login_r2
            r2_token = login_r2["token"]
            assert login_r2["user"]["external_id"] == "2400040118"
            assert login_r2["user"]["department"] == "Electronics and Communication Engineering"

            # Must NOT leak 2520030341's CGPA (8.5) or exam_results onto 2400040118!
            st, erp_r2_init = _http_json(base, "GET", "/api/tenants/klu/erp/portal?module=cgpa", token=r2_token)
            assert st == 200
            assert erp_r2_init["erp"]["cgpa"] is None
            assert erp_r2_init["erp"]["exam_results"] == []
            assert any(f["amount_inr"] == 127500 for f in erp_r2_init["erp"]["fee_items"])

            # Cross-student roll-number mismatch must be strictly blocked (HTTP 409)
            st, mismatch_out = _http_json(
                base,
                "POST",
                "/api/tenants/klu/erp/sync-live",
                {"detected_roll_no": "2520030341", "cgpa": 8.5},
                token=r2_token,
            )
            assert st == 409, mismatch_out

            # Real-time live KLERP sync for 2400040118 updates profile, CGPA, attendance & dashboard live!
            st, sync_r2 = _http_json(
                base,
                "POST",
                "/api/tenants/klu/erp/sync-live",
                {
                    "source_page": "auto_full_sync",
                    "detected_roll_no": "2400040118",
                    "student_profile": {
                        "full_name": "Rohan Verma",
                        "department": "Electronics and Communication Engineering",
                        "section": "ECE-S3",
                    },
                    "cgpa": 9.42,
                    "sgpa_history": [{"semester": "2025-2026 Odd Sem", "sgpa": 9.42, "credits": 22.0, "backlogs": 0}],
                    "exam_results": [
                        {"code": "24EC3101R", "course": "VLSI DESIGN", "grade": "O", "grade_point": 10, "credits": 4, "promotion": "P", "academic_year": "2025-2026", "semester": "Odd Sem"}
                    ],
                    "attendance": [
                        {"code": "24EC3101R", "course": "VLSI DESIGN", "attended": 48, "conducted": 50, "pct": 96.0, "marks": 5, "status": "Eligible"}
                    ],
                },
                token=r2_token,
            )
            assert st == 200, sync_r2
            st, dash_r2 = _http_json(base, "GET", "/api/tenants/klu/dashboard", token=r2_token)
            assert st == 200
            assert dash_r2["student"]["full_name"] == "Rohan Verma"
            assert dash_r2["student"]["section"] == "ECE-S3"
            assert dash_r2["erp_summary"]["cgpa"] == 9.42

            st, chat_r2_cgpa = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "What is my cgpa and semester result?"},
                token=r2_token,
            )
            assert st == 200
            assert "9.42" in chat_r2_cgpa["answer"] and "Rohan Verma" in chat_r2_cgpa["answer"]

            # Direct KLERP Bridge Login for a 3rd roll number (2300080225 — AI & DS)
            st, bridge_r3 = _http_json(
                base,
                "POST",
                "/api/auth/klu/erp-bridge-login",
                {
                    "roll_no": "2300080225",
                    "student_profile": {"full_name": "Priya Nair", "section": "AIDS-S2"},
                    "cgpa": 9.15,
                },
            )
            assert st == 200, bridge_r3
            assert bridge_r3["user"]["external_id"] == "2300080225"
            assert bridge_r3["user"]["full_name"] == "Priya Nair"
            assert bridge_r3["erp"]["cgpa"] == 9.15
            results["multi_roll_number_realtime_erp_sync"] = "PASS"

            # 4d. AI Suites 1–4 Verification (Predictive Academic Risk, Career/Resume/Interview, Multimodal Quiz/Voice, Agentic ERP)
            # Suite 1: Predictive Attendance Safe-Skips & Target CGPA Planner
            st, pred_r2 = _http_json(
                base,
                "GET",
                "/api/tenants/klu/ai/predictions?target_cgpa=9.5&target_attendance_pct=75&upcoming_credits=22",
                token=r2_token,
            )
            assert st == 200, pred_r2
            assert pred_r2["attendance_prediction"]["has_live_counts"] is True
            assert pred_r2["attendance_prediction"]["subjects"][0]["safe_skips_above_75"] > 0
            assert pred_r2["cgpa_prediction"]["current_cgpa"] == 9.42
            assert pred_r2["cgpa_prediction"]["required_sgpa"] > 0

            # Suite 2: Career Placement Matcher, ATS Resume & Mock Interview Evaluator
            st, car_r2 = _http_json(base, "GET", "/api/tenants/klu/ai/career", token=r2_token)
            assert st == 200, car_r2
            assert "Super Dream" in car_r2["placement_tier"]
            assert "ROHAN VERMA" in car_r2["ats_resume_markdown"]
            st, iv_q = _http_json(base, "GET", "/api/tenants/klu/ai/mock-interview/question?track_id=sde&index=0", token=r2_token)
            assert st == 200 and iv_q["qid"] == "sde-1"
            st, iv_eval = _http_json(
                base,
                "POST",
                "/api/tenants/klu/ai/mock-interview/evaluate",
                {
                    "qid": "sde-1",
                    "answer_text": "First, enforce an idempotency key with a unique index in the database transaction, use Redis cache for fast lookups, and handle webhook retry safely.",
                },
                token=r2_token,
            )
            assert st == 200 and iv_eval["score"] >= 50

            # Suite 3: Multimodal Circular / Notes Study Pack (Summary, Deadlines, Flashcards, 5-MCQ Quiz) + Telugu/Hindi Chat
            st, pack_res = _http_json(
                base,
                "POST",
                "/api/tenants/klu/ai/study-pack",
                {
                    "title": "Odd Sem Exam Circular",
                    "raw_text": (
                        "KL University Exam Circular dated 12 December 2026. "
                        "Students enrolled in 25SC2107E must maintain 75% attendance eligibility. "
                        "End-Semester Exam Fee of Rs. 2,500 must be paid before 18 December 2026. "
                        "Merit Scholarship retention requires 8.0 CGPA with zero backlogs."
                    ),
                },
                token=r2_token,
            )
            assert st == 200, pack_res
            assert len(pack_res["flashcards"]) >= 2 and len(pack_res["quiz"]) >= 2
            assert "25SC2107E" in pack_res["extracted_highlights"]["course_codes"]

            st, te_chat = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "how many classes can i skip in attendance?", "language": "te"},
                token=r2_token,
            )
            assert st == 200 and "తెలుగు" in te_chat["answer"] and te_chat["ai_skill"] == "predictive_attendance"

            # Suite 4: Daily AI Briefing + Agentic Counsellor Letter, Support Ticket & Chat Fee Proposal
            st, brief_r2 = _http_json(base, "GET", "/api/tenants/klu/ai/briefing", token=r2_token)
            assert st == 200 and len(brief_r2["bullets"]) == 3

            st, agent_chat_letter = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "Draft a medical leave condonation letter to my counsellor"},
                token=r2_token,
            )
            assert st == 200 and agent_chat_letter["ai_skill"] == "agentic_counsellor_letter"
            assert agent_chat_letter["agentic_ticket"]["ticket_id"].startswith("TKT-")

            st, agent_fee_prop = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "pay my exam fee"},
                token=r2_token,
            )
            assert st == 200 and agent_fee_prop["ai_skill"] == "agentic_fee_proposal"
            assert agent_fee_prop["agentic_fee_proposal"]["due_inr"] == 2500
            results["ai_suites_1_to_4_predictive_career_multimodal_agentic"] = "PASS"
            results["student_dashboard_and_rag"] = "PASS"
            results["sso_erp_portal_redirect_and_fee_payment"] = "PASS"

            # 5. New Institution Registration (Option B: both YES and NO ERP workflows)
            st, reg_yes = _http_json(
                base,
                "POST",
                "/api/institutions/register",
                {
                    "institution_name": "Sunrise Institute of Technology",
                    "institution_type": "Autonomous Engineering College",
                    "official_email": "registrar@sunrise-tech.edu.in",
                    "contact_person": "Dr. M. Rao",
                    "phone_number": "+91 9848012345",
                    "website": "https://sunrise-tech.edu.in",
                    "country": "India",
                    "state": "Telangana",
                    "city": "Hyderabad",
                    "has_erp": True,
                    "erp_name": "SunriseERP",
                    "erp_provider": "Samarth",
                    "erp_website": "https://erp.sunrise-tech.edu.in",
                    "api_availability": "Authorized REST API",
                    "integration_docs": "https://erp.sunrise-tech.edu.in/docs",
                    "export_formats": "CSV, JSON",
                },
            )
            assert st == 201, reg_yes
            sunrise_req_id = reg_yes["request_id"]

            st, reg_no = _http_json(
                base,
                "POST",
                "/api/institutions/register",
                {
                    "institution_name": "Coastal Arts College",
                    "institution_type": "Arts, Science & Commerce College",
                    "official_email": "principal@coastalarts.edu.in",
                    "contact_person": "Prof. K. Devi",
                    "phone_number": "+91 9848099999",
                    "website": "https://coastalarts.edu.in",
                    "country": "India",
                    "state": "Andhra Pradesh",
                    "city": "Guntur",
                    "has_erp": False,
                    "requirements_notes": "Need AI assistant for admissions, fees and academic calendar.",
                },
            )
            assert st == 201, reg_no
            assert "administrator-reviewed service request" in reg_no["message"]
            results["institution_registration"] = "PASS"

            # 6. RBAC: Student cannot access Super Admin or Sync Admin endpoints
            st, _ = _http_json(base, "GET", "/api/superadmin/overview", token=klu_student_token)
            assert st == 403
            st, _ = _http_json(base, "GET", "/api/admin/tenants/klu/sync/status", token=klu_student_token)
            assert st == 403

            # Mint Super Admin session via TenantManager DB for automated verification
            tm = app.state.tenant_manager
            sa_user = tm.db.get_user("platform", "super_admin")
            sa_token = tm.db.create_session(
                user_id=sa_user["id"],
                tenant_id="platform",
                external_id="super_admin",
                role="super_admin",
                auth_method="test_harness",
                profile={"external_id": "super_admin", "full_name": sa_user["full_name"], "role": "super_admin", "tenant_id": "platform"},
            )

            # 7. Super Admin Approves Sunrise Institute -> Isolated Tenant Provisioned!
            st, approved = _http_json(
                base,
                "POST",
                f"/api/superadmin/requests/{sunrise_req_id}/approve",
                {"notes": "Verified institutional domain", "custom_slug": "sunrise"},
                token=sa_token,
            )
            assert st == 200, approved
            assert approved["tenant"]["tenant_id"] == "sunrise"

            # Sunrise now appears in public university directory
            st, unis_after = _http_json(base, "GET", "/api/universities")
            assert any(u["tenant_id"] == "sunrise" for u in unis_after["universities"])

            # 8. Strict Multi-Tenant Data Isolation Check!
            # KLU student CANNOT chat on Sunrise's endpoint
            st, _ = _http_json(
                base,
                "POST",
                "/api/tenants/sunrise/chat",
                {"question": "Where is Sunrise Institute located?"},
                token=klu_student_token,
            )
            assert st == 403

            # Sunrise student logs in via SSO and queries Sunrise KB
            sunrise_student_token = _http_json(
                base,
                "POST",
                "/api/auth/sunrise/sso-callback",
                {
                    "assertion": create_sso_assertion(
                        {
                            "tenant_id": "sunrise",
                            "external_id": "SUN202601",
                            "full_name": "A.anya Sharma",
                            "department": "AI & ML",
                            "academic_year": "2026-27",
                            "section": "A",
                            "role": "student",
                            "exp": time.time() + 600,
                        },
                        "test-sso-secret-key-2026",
                    )
                },
            )[1]["token"]

            st, sun_chat = _http_json(
                base,
                "POST",
                "/api/tenants/sunrise/chat",
                {"question": "Where is Sunrise Institute of Technology located?"},
                token=sunrise_student_token,
            )
            assert st == 200
            assert "Hyderabad" in sun_chat["answer"]
            assert sun_chat["tenant_id"] == "sunrise"

            # Sunrise student asking KLU-specific question must NOT leak KLU's 573 docs!
            st, sun_no_leak = _http_json(
                base,
                "POST",
                "/api/tenants/sunrise/chat",
                {"question": "What is the hostel fee at Nilagiri Hostel Vaddeswaram?"},
                token=sunrise_student_token,
            )
            assert st == 200
            assert "1,08,600" not in sun_no_leak["answer"]
            assert "Vaddeswaram" not in sun_no_leak["answer"]
            results["multi_tenant_isolation"] = "PASS"

            # 9. Automatic ERP Synchronization: Add, Modify, Delete, Webhook, DB Sync & Failure Retention
            klu_admin = tm.db.get_user("klu", "klu_admin")
            klu_admin_token = tm.db.create_session(
                user_id=klu_admin["id"],
                tenant_id="klu",
                external_id="klu_admin",
                role="tenant_admin",
                auth_method="test_harness",
                profile={"external_id": "klu_admin", "full_name": klu_admin["full_name"], "role": "tenant_admin", "tenant_id": "klu"},
            )

            # 9a. Upload v1 (Add 3 records)
            csv_v1 = (repo_root / "data" / "sample_erp_updates" / "klu_erp_delta_v1_add.csv").read_text(encoding="utf-8")
            st, up1 = _http_json(
                base,
                "POST",
                "/api/admin/tenants/klu/sync/upload",
                {"filename": "klu_erp_delta_v1_add.csv", "content": csv_v1, "snapshot_mode": False},
                token=klu_admin_token,
            )
            assert st == 200, up1
            assert up1["added"] == 3 and up1["updated"] == 0 and up1["deleted"] == 0
            assert up1["status_indicator"] == "GREEN"

            # Chatbot immediately answers from the newly synced circular!
            st, synced_ans1 = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "When is the 2026 Summer Supplementary Exam registration?"},
                token=klu_student_token,
            )
            assert "18 May 2026" in synced_ans1["answer"]

            # 9b. Upload v2 (1 modified, 1 unchanged, 1 deleted) -> incremental re-indexing!
            csv_v2 = (repo_root / "data" / "sample_erp_updates" / "klu_erp_delta_v2_modify_and_delete.csv").read_text(encoding="utf-8")
            st, up2 = _http_json(
                base,
                "POST",
                "/api/admin/tenants/klu/sync/upload",
                {"filename": "klu_erp_delta_v2.csv", "content": csv_v2, "snapshot_mode": False},
                token=klu_admin_token,
            )
            assert st == 200, up2
            assert up2["added"] == 0 and up2["updated"] == 1 and up2["deleted"] == 1 and up2["unchanged"] == 1

            # Chatbot immediately reflects the UPDATED deadline (30 May 2026)!
            st, synced_ans2 = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "When is the 2026 Summer Supplementary Exam registration?"},
                token=klu_student_token,
            )
            assert "30 May 2026" in synced_ans2["answer"]

            # 9c. Webhook Push (HMAC-SHA256 verified)
            webhook_payload = json.dumps(
                {
                    "records": [
                        {
                            "doc_id": "WEBHOOK-01",
                            "category": "events",
                            "question": "When is the Annual Robotics Symposium 2026?",
                            "answer": "The Annual Robotics Symposium 2026 will be held on 14 October 2026 at the Peacock Hall Auditorium.",
                            "source_id": "ERP-WEBHOOK",
                        }
                    ]
                }
            ).encode("utf-8")
            sig = hmac.new(b"test-webhook-secret-2026", webhook_payload, hashlib.sha256).hexdigest()
            req_wh = urllib.request.Request(
                base + "/api/webhooks/erp/klu",
                data=webhook_payload,
                headers={"Content-Type": "application/json", "X-CampusAI-Signature": f"sha256={sig}"},
                method="POST",
            )
            with urllib.request.urlopen(req_wh, timeout=15) as wh_resp:
                wh_out = json.loads(wh_resp.read().decode("utf-8"))
                assert wh_out["added"] == 1

            st, wh_ans = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "When is the Annual Robotics Symposium 2026?"},
                token=klu_student_token,
            )
            assert "14 October 2026" in wh_ans["answer"]

            # 9d. Authorized Read-Only DB Synchronization Test
            ext_db_path = tmp_path / "external_erp_readonly.sqlite"
            conn = sqlite3.connect(str(ext_db_path))
            conn.execute("CREATE TABLE erp_notices (doc_id TEXT, category TEXT, question TEXT, answer TEXT, source_id TEXT)")
            conn.execute(
                "INSERT INTO erp_notices VALUES ('DB-SYNC-01', 'library', 'What is the 24x7 Exam Week Reading Room timing?', 'During end-semester exam weeks, the Central Library Ground Floor Reading Room stays open 24 hours.', 'ERP-DB')"
            )
            conn.commit()
            conn.close()
            os.environ["TEST_ERP_SQLITE_DSN"] = str(ext_db_path)

            st, _ = _http_json(
                base,
                "POST",
                "/api/admin/tenants/klu/sync/schedule",
                {
                    "schedule_interval": "15m",
                    "connector_type": "authorized_db",
                    "erp_name": "KLERP Read Replica",
                    "db_dsn_env_var": "TEST_ERP_SQLITE_DSN",
                    "db_query": "SELECT doc_id, category, question, answer, source_id FROM erp_notices",
                    "webhook_enabled": True,
                },
                token=klu_admin_token,
            )
            assert st == 200
            st, db_sync = _http_json(base, "POST", "/api/admin/tenants/klu/sync/run", {"rebuild": False}, token=klu_admin_token)
            assert st == 200 and db_sync["added"] == 1

            st, db_ans = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "What is the 24x7 Exam Week Reading Room timing?"},
                token=klu_student_token,
            )
            assert "24 hours" in db_ans["answer"]

            # 9e. Failure Resilience: Upload invalid JSON -> Status RED, retains last good dataset!
            st, fail_out = _http_json(
                base,
                "POST",
                "/api/admin/tenants/klu/sync/upload",
                {"filename": "corrupt.json", "content": "{not-valid-json", "snapshot_mode": False},
                token=klu_admin_token,
            )
            assert st == 400
            st, sync_st = _http_json(base, "GET", "/api/admin/tenants/klu/sync/status", token=klu_admin_token)
            assert sync_st["connector"]["status_indicator"] == "RED"
            assert sync_st["connector"]["failed_attempts"] >= 1

            # Chatbot STILL serves the last verified knowledge base without interruption!
            st, still_works = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "When is the 2026 Summer Supplementary Exam registration?"},
                token=klu_student_token,
            )
            assert st == 200 and "30 May 2026" in still_works["answer"]
            results["erp_sync_add_modify_delete_webhook_db_resilience"] = "PASS"

            # 9f. Suite 5: Admin AI Intelligence, Knowledge-Gap Detector & 1-Click Live Vector KB FAQ Publisher
            # Ask an out-of-kb question so the Knowledge-Gap Detector captures it
            st, ungrounded_q = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "What is the Quantum Drone Racing Lab registration code?"},
                token=klu_student_token,
            )
            assert st == 200
            st, admin_ai = _http_json(base, "GET", "/api/admin/tenants/klu/ai/intelligence", token=klu_admin_token)
            assert st == 200, admin_ai
            assert admin_ai["total_analyzed_queries"] >= 5
            assert len(admin_ai["agentic_support_tickets"]) >= 1

            # Publish a verified FAQ directly from Admin AI Gap Resolver into the live VectorStore!
            st, pub_faq = _http_json(
                base,
                "POST",
                "/api/admin/tenants/klu/ai/publish-faq",
                {
                    "question": "What is the Quantum Drone Racing Lab registration code?",
                    "answer": "The Quantum Drone Racing Lab uses elective registration code 26AE4999E in the KLERP Academic Registration portal (Room R-510).",
                    "category": "academics",
                },
                token=klu_admin_token,
            )
            assert st == 200 and pub_faq["status"] == "PUBLISHED"

            # Student asks the exact question again -> now answered immediately with 26AE4999E!
            st, resolved_q = _http_json(
                base,
                "POST",
                "/api/tenants/klu/chat",
                {"question": "What is the Quantum Drone Racing Lab registration code?"},
                token=klu_student_token,
            )
            assert st == 200 and "26AE4999E" in resolved_q["answer"]
            results["ai_suite_5_admin_knowledge_gap_and_sentiment"] = "PASS"

            # 10. MongoDB Persistence, Collection Retrieval & Zero-Data-Loss Cold Restart Proof!
            st, db_status = _http_json(base, "GET", "/api/superadmin/database/status", token=sa_token)
            assert st == 200
            assert db_status["backend"] == "MongoDB"
            assert db_status["collection_counts"]["tenants"] >= 2
            assert db_status["collection_counts"]["kb_documents"] >= 580
            assert db_status["collection_counts"]["chat_history"] >= 6

            # Retrieve stored records directly from MongoDB collections
            st, mongo_tenants = _http_json(
                base, "GET", "/api/superadmin/database/collections/tenants", token=sa_token
            )
            assert st == 200 and mongo_tenants["total_matching"] >= 2

            st, backup_res = _http_json(base, "POST", "/api/superadmin/database/backup", {}, token=sa_token)
            assert st == 200

            st, exported_snap = _http_json(base, "GET", "/api/superadmin/database/export", token=sa_token)
            assert st == 200 and exported_snap["schema_version"] == "2.0-mongodb"

            # Simulate complete ECS container replacement: wipe index & tenant folders, keep ONLY MongoDB snapshot!
            import shutil
            from campus_ai.tenant_manager import TenantManager

            shutil.rmtree(tmp_path / "klu_index", ignore_errors=True)
            shutil.rmtree(tmp_path / "tenants", ignore_errors=True)

            # Boot a brand-new TenantManager hydrated solely from the persisted MongoDB state
            fresh_tm = TenantManager(db_path=tmp_path / "platform.db")
            # 1) Dynamically provisioned 'sunrise' university survived container wipe!
            sunrise_restored = fresh_tm.get_assistant("sunrise")
            assert "Hyderabad" in sunrise_restored.answer("Where is Sunrise Institute of Technology located?").answer

            # 2) Uploaded ERP updates, webhook events, and DB sync rows for 'klu' survived container wipe!
            klu_restored = fresh_tm.get_assistant("klu")
            assert "30 May 2026" in klu_restored.answer("When is the 2026 Summer Supplementary Exam registration?").answer
            assert "14 October 2026" in klu_restored.answer("When is the Annual Robotics Symposium 2026?").answer
            assert "24 hours" in klu_restored.answer("What is the 24x7 Exam Week Reading Room timing?").answer

            # 3) Student chat history, ERP fee payment receipt, institution requests, and sync runs survived with ZERO data loss!
            restored_hist = fresh_tm.db.get_user_chat_history("klu", "2520030341")
            assert len(restored_hist) >= 6
            assert len(fresh_tm.db.list_institution_requests()) == 2
            assert len(fresh_tm.db.list_sync_runs("klu")) >= 4
            restored_erp = fresh_tm.erp_portal.get_or_create_student_erp("klu", {"external_id": "2520030341"})
            assert any(t["amount_inr"] == 147500 for t in restored_erp["transactions"])

            # 11. Real-Time ERP Username/Password Authentication & MongoDB Profile Sync Check
            # First login with student's own username & password enrolls & syncs profile in MongoDB
            rt1 = fresh_tm.erp_auth.authenticate_realtime(
                tenant_id="klu",
                tenant_name="KL University",
                username="2520030341",
                password="MyCustomStudentPassword#99",
            )
            assert rt1["realtime_synced"] is True
            assert rt1["user"]["full_name"] == "VG Shanmukhasai"
            assert rt1["user"]["department"] == "Computer Science and Engineering"

            # Subsequent login with the SAME password succeeds via MongoDB ERP directory
            rt2 = fresh_tm.erp_auth.authenticate_realtime(
                tenant_id="klu",
                tenant_name="KL University",
                username="2520030341",
                password="MyCustomStudentPassword#99",
            )
            assert rt2["auth_source"] == "mongodb_erp_directory_verified"

            # Subsequent login with a WRONG password must be strictly rejected when strict verifier is enabled!
            os.environ["CAMPUS_AI_STRICT_LOCAL_VERIFIER"] = "true"
            try:
                fresh_tm.erp_auth.authenticate_realtime(
                    tenant_id="klu",
                    tenant_name="KL University",
                    username="2520030341",
                    password="WrongPassword123",
                )
                raise AssertionError("Expected PermissionError for wrong password")
            except PermissionError:
                pass
            finally:
                os.environ["CAMPUS_AI_STRICT_LOCAL_VERIFIER"] = "false"

            # New unseen 10-digit KLU roll number (e.g. 2520040112 -> 04 = ECE) auto-syncs live profile!
            rt_new = fresh_tm.erp_auth.authenticate_realtime(
                tenant_id="klu",
                tenant_name="KL University",
                username="2520040112",
                password="EceStudentPass!2026",
            )
            assert rt_new["user"]["department"] == "Electronics and Communication Engineering"
            results["mongodb_persistence_and_zero_data_loss_recovery"] = "PASS"
            results["realtime_erp_username_password_auth"] = "PASS"

            return results
        finally:
            server.should_exit = True
            thread.join(timeout=5)


def test_full_multi_university_platform():
    summary = run_all_platform_checks()
    assert all(v == "PASS" for v in summary.values())


if __name__ == "__main__":
    out = run_all_platform_checks()
    print(json.dumps({"verification": "ALL_PASSED", "checks": out}, indent=2))
