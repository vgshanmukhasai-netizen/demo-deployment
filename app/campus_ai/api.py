"""FastAPI service exposing the Multi-University Campus AI ERP Assistant Platform."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from .ai_intelligence import localize_answer
from .config import get_settings
from .erp_portal import (
    ERP_MODULES_SPEC,
    detect_erp_navigation_request,
    get_erp_module_quick_links,
    get_erp_module_url,
    parse_raw_klerp_content,
)
from .platform_db import verify_password, verify_sso_assertion
from .rag import CampusAssistant
from .sync_engine import extract_records_from_bytes
from .tenant_manager import TenantManager

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("campus_ai")

STATIC_DIR = Path(__file__).parent / "static"


# --------------------------------------------------------------------------- #
# Request Schemas
# --------------------------------------------------------------------------- #
class Turn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    history: list[Turn] = Field(default_factory=list, max_length=20)
    language: str = Field(default="en", pattern="^(en|te|hi)$")


class IntentRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=1, max_length=256)
    challenge_id: str = Field(default="", max_length=512)
    verification_code: str = Field(default="", max_length=32)
    auth_channel: str = Field(default="authorized_directory", max_length=40)


class SSOCallbackRequest(BaseModel):
    assertion: str = Field(min_length=10, max_length=8000)


class InstitutionRegistrationRequest(BaseModel):
    institution_name: str = Field(min_length=2, max_length=200)
    institution_type: str = Field(min_length=2, max_length=100)
    official_email: str = Field(min_length=5, max_length=160)
    contact_person: str = Field(min_length=2, max_length=120)
    phone_number: str = Field(min_length=6, max_length=40)
    website: str = Field(min_length=4, max_length=250)
    country: str = Field(min_length=2, max_length=80)
    state: str = Field(min_length=2, max_length=80)
    city: str = Field(min_length=2, max_length=80)
    has_erp: bool
    erp_name: str = Field(default="", max_length=160)
    erp_provider: str = Field(default="", max_length=160)
    erp_website: str = Field(default="", max_length=250)
    api_availability: str = Field(default="", max_length=120)
    integration_docs: str = Field(default="", max_length=500)
    export_formats: str = Field(default="", max_length=200)
    requirements_notes: str = Field(default="", max_length=2000)


class DatasetUploadRequest(BaseModel):
    filename: str = Field(default="updated_dataset.csv", max_length=200)
    content: str = Field(min_length=1, max_length=2_000_000)
    snapshot_mode: bool = False


class SyncScheduleUpdateRequest(BaseModel):
    schedule_interval: str = Field(default="6h", pattern="^(manual|15m|30m|1h|6h|24h|daily)$")
    connector_type: str = Field(default="scheduled_export", pattern="^(admin_upload|scheduled_export|authorized_api|authorized_db)$")
    erp_name: str = Field(default="", max_length=160)
    endpoint_url: str = Field(default="", max_length=400)
    auth_env_var: str = Field(default="", max_length=120)
    export_path: str = Field(default="", max_length=400)
    db_dsn_env_var: str = Field(default="", max_length=120)
    db_query: str = Field(default="", max_length=1000)
    webhook_enabled: bool = True


class SyncRunTriggerRequest(BaseModel):
    rebuild: bool = False


class ReviewDecisionRequest(BaseModel):
    notes: str = Field(default="", max_length=1000)
    custom_slug: str = Field(default="", max_length=32)


class TenantStatusUpdateRequest(BaseModel):
    status: str = Field(pattern="^(active|inactive)$")


# --------------------------------------------------------------------------- #
# Campus Services Catalog (Section 3 - Personalized Student Dashboard)
# --------------------------------------------------------------------------- #
STUDENT_SERVICES_CATALOG: list[dict[str, Any]] = [
    {
        "id": "ai_assistant",
        "title": "AI Chat Assistant",
        "icon": "sparkles",
        "description": "Ask any campus question grounded in verified institutional records.",
        "erp_module": "Home",
        "erp_module_id": "home",
        "sample_prompts": [
            "What scholarships are available and how do I retain them?",
            "Tell me about campus facilities and incubation centres",
        ],
    },
    {
        "id": "fees",
        "title": "Fee Payments",
        "icon": "credit-card",
        "description": "Tuition structure, semester fees, merit scholarships & online ERP payment steps.",
        "erp_module": "Fee Payments",
        "erp_module_id": "fee_payments",
        "sample_prompts": [
            "What is the B.Tech CSE fee per semester?",
            "How do I pay my tuition and hostel fees in the ERP?",
            "Scholarship for KLEEE rank 101-1500 in CSE",
        ],
    },
    {
        "id": "attendance",
        "title": "Attendance",
        "icon": "check-circle",
        "description": "Minimum 75% eligibility rules, attendance marks slabs & detention (DT) policy.",
        "erp_module": "Attendance register",
        "erp_module_id": "attendance",
        "sample_prompts": [
            "What is the minimum attendance required for end-semester exams?",
            "How many marks are awarded for attendance percentage?",
            "Where can I check my subject-wise attendance in ERP?",
        ],
    },
    {
        "id": "examination",
        "title": "Examination",
        "icon": "file-text",
        "description": "In-Sem & End-Sem schedules, hall ticket download, exam fee & result codes.",
        "erp_module": "Exam Section",
        "erp_module_id": "exams",
        "sample_prompts": [
            "How do I download my exam hall ticket from ERP?",
            "When are the In-Sem mid semester exams conducted?",
            "What do DT, NA and NR mean in results?",
        ],
    },
    {
        "id": "timetable",
        "title": "Timetable",
        "icon": "calendar",
        "description": "Class timetable lookup, semester/trimester pattern & course registration windows.",
        "erp_module": "Time Tables",
        "erp_module_id": "timetable",
        "sample_prompts": [
            "How do I view my class timetable in the ERP?",
            "What is the semester and trimester pattern?",
            "How do I register or add/drop courses?",
        ],
    },
    {
        "id": "library",
        "title": "Library",
        "icon": "book-open",
        "description": "Central Library hours, UG/PG book limits, remote digital library & past papers.",
        "erp_module": "Library",
        "erp_module_id": "library",
        "sample_prompts": [
            "What are the Central Library timings on weekdays and Sundays?",
            "How many books can UG students borrow and renew?",
            "How do I access IEEE/Springer e-resources from home?",
        ],
    },
    {
        "id": "hostel",
        "title": "Hostel",
        "icon": "home",
        "description": "AC/Non-AC room categories, Lotus & Nilagiri tariffs, mess & Wi-Fi timings.",
        "erp_module": "Hostel Management",
        "erp_module_id": "hostel",
        "sample_prompts": [
            "What is the hostel fee for Non-AC 4-Bed and AC Attached rooms?",
            "What is included in the hostel mess fee and how is electricity billed?",
            "What are the hostel Wi-Fi timings and facilities?",
        ],
    },
    {
        "id": "placements",
        "title": "Placements",
        "icon": "briefcase",
        "description": "Placement statistics, top recruiters, CRT training & Season 1/2 drives.",
        "erp_module": "Career Choice",
        "erp_module_id": "placements",
        "sample_prompts": [
            "What is the highest and average placement package?",
            "Which top companies visit for campus placements?",
            "When do Placement Season 1 and CRT training start?",
        ],
    },
    {
        "id": "academics",
        "title": "Academic Information",
        "icon": "graduation-cap",
        "description": "Programs offered, academic calendar, laptop specs & Social Immersive Learning.",
        "erp_module": "Courses",
        "erp_module_id": "courses",
        "sample_prompts": [
            "Where can I find the 2026-27 academic calendar?",
            "What are the recommended laptop specifications for B.Tech?",
            "Where do I upload Social Immersive Learning proofs?",
        ],
    },
    {
        "id": "student_services",
        "title": "Student Services",
        "icon": "shield",
        "description": "Clubs, SAMYAK fest, counselling diary, transport, anti-ragging & grievances.",
        "erp_module": "Counselling Diary",
        "erp_module_id": "counselling",
        "sample_prompts": [
            "What technical and cultural clubs are active on campus?",
            "Who do I contact for anti-ragging or student grievances?",
            "How do I check college bus routes in ERP?",
        ],
    },
]


# --------------------------------------------------------------------------- #
# Lifespan & Helpers
# --------------------------------------------------------------------------- #
import threading

_INIT_LOCK = threading.Lock()


def _ensure_app_initialized(target_app: FastAPI) -> TenantManager:
    tm = getattr(target_app.state, "tenant_manager", None)
    if tm is not None:
        return tm
    with _INIT_LOCK:
        tm = getattr(target_app.state, "tenant_manager", None)
        if tm is not None:
            return tm
        t0 = time.perf_counter()
        settings = get_settings()
        tm = TenantManager(settings)
        klu_assistant = tm.get_assistant("klu")
        target_app.state.settings = settings
        target_app.state.tenant_manager = tm
        # Keep app.state.assistant pointing to KL University for backward compatibility
        target_app.state.assistant = klu_assistant
        target_app.state.started = time.time()
        log.info(
            "Campus AI Multi-University Platform ready in %.2fs (tenants=%d, klu_docs=%d)",
            time.perf_counter() - t0,
            len(tm.db.list_tenants()),
            len(klu_assistant.store.documents),
        )
        return tm


@asynccontextmanager
async def lifespan(app: FastAPI):
    tm = _ensure_app_initialized(app)
    is_serverless = bool(os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))
    if not is_serverless:
        await tm.start_scheduler(poll_seconds=30)
    try:
        yield
    finally:
        if not is_serverless:
            await tm.stop_scheduler()


app = FastAPI(
    title="CAMPUS AI - Multi-University AI ERP Assistant Platform",
    description="One Intelligent Platform. Every Campus. Every Service.",
    version=__version__,
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in get_settings().cors_origins.split(",")],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    _ensure_app_initialized(request.app)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _extract_bearer(authorization: str | None) -> str:
    if not authorization:
        return ""
    parts = authorization.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return ""


def get_optional_session(
    request: Request, authorization: str | None = Header(default=None)
) -> dict[str, Any] | None:
    token = _extract_bearer(authorization)
    if not token:
        return None
    tm: TenantManager = request.app.state.tenant_manager
    return tm.db.get_session(token)


def require_session(
    session: dict[str, Any] | None = Depends(get_optional_session),
) -> dict[str, Any]:
    if not session:
        raise HTTPException(status_code=401, detail="Authentication required")
    return session


def require_tenant_member(tenant_id: str, session: dict[str, Any]) -> None:
    """Enforce strict multi-tenant boundary: users can only access their own university."""
    if session["role"] == "super_admin":
        return
    if session["tenant_id"] != tenant_id:
        raise HTTPException(
            status_code=403,
            detail=f"Tenant isolation violation: session belongs to '{session['tenant_id']}', cannot access '{tenant_id}'",
        )


def require_tenant_admin(tenant_id: str, session: dict[str, Any]) -> None:
    if session["role"] == "super_admin":
        return
    if session["role"] != "tenant_admin" or session["tenant_id"] != tenant_id:
        raise HTTPException(status_code=403, detail="Institution administrator privileges required")


def require_super_admin(session: dict[str, Any] = Depends(require_session)) -> dict[str, Any]:
    if session["role"] != "super_admin":
        raise HTTPException(status_code=403, detail="Super Administrator privileges required")
    return session


def _public_tenant_view(tenant: dict[str, Any], connector: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "tenant_id": tenant["tenant_id"],
        "name": tenant["name"],
        "short_name": tenant["short_name"],
        "institution_type": tenant["institution_type"],
        "location": tenant["location"],
        "city": tenant["city"],
        "state": tenant["state"],
        "country": tenant["country"],
        "website": tenant["website"],
        "logo_text": tenant["logo_text"],
        "theme_primary": tenant["theme_primary"],
        "theme_secondary": tenant["theme_secondary"],
        "erp_available": bool(tenant["erp_available"]),
        "erp_name": tenant["erp_name"],
        "erp_url": tenant["erp_url"],
        "forgot_pwd_url": tenant["forgot_pwd_url"] or tenant["erp_url"],
        "parent_reg_url": tenant["parent_reg_url"] or tenant["erp_url"],
        "mfa_reg_url": tenant["mfa_reg_url"] or tenant["erp_url"],
        "status": tenant["status"],
        "indexed_documents": (connector or {}).get("indexed_documents", 0),
        "sync_status": (connector or {}).get("status_indicator", "GREEN"),
        "last_synced_at": (connector or {}).get("last_success_at"),
    }


# --------------------------------------------------------------------------- #
# Core Ops & Backward-Compatible Endpoints
# --------------------------------------------------------------------------- #
@app.get("/health", tags=["ops"])
def health(request: Request) -> dict:
    assistant: CampusAssistant | None = getattr(request.app.state, "assistant", None)
    if assistant is None:
        raise HTTPException(503, "starting")
    return {"status": "ok", "version": __version__, "platform": "CAMPUS AI"}


@app.get("/api/info", tags=["ops"])
def info(request: Request) -> dict:
    s = request.app.state.settings
    a: CampusAssistant = request.app.state.assistant
    tm: TenantManager = request.app.state.tenant_manager
    db_health = tm.db.get_database_health()
    return {
        "platform": "CAMPUS AI",
        "tagline": "One Intelligent Platform. Every Campus. Every Service.",
        "version": __version__,
        "environment": s.environment,
        "database_backend": db_health["backend"],
        "database_mode": db_health["engine_mode"],
        "embeddings_provider": s.embeddings_provider,
        "llm_provider": s.llm_provider,
        "llm_model": s.bedrock_llm_model_id if s.llm_provider == "bedrock" else None,
        "documents": len(a.store.documents),
        "active_universities": len(tm.db.list_tenants(active_only=True)),
        "uptime_s": round(time.time() - request.app.state.started),
    }


@app.post("/api/chat", tags=["assistant"])
def chat(
    req: ChatRequest,
    request: Request,
    session: dict[str, Any] | None = Depends(get_optional_session),
) -> dict:
    """Chat endpoint. Uses authenticated user's isolated tenant if signed in, else KL University default."""
    tm: TenantManager = request.app.state.tenant_manager
    tid = session["tenant_id"] if (session and session["tenant_id"] != "platform") else "klu"
    try:
        assistant = tm.get_assistant(tid)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(403, str(exc)) from exc

    resp = assistant.answer(req.question, [t.model_dump() for t in req.history])
    out = resp.to_dict()
    if session:
        tm.db.record_chat_exchange(
            tenant_id=tid,
            user_external_id=session["external_id"],
            question=req.question,
            response=out,
        )
    return out


@app.post("/api/intent", tags=["assistant"])
def intent(req: IntentRequest, request: Request) -> dict:
    p = request.app.state.assistant.classifier.predict(req.text)
    return {"intent": p.intent, "confidence": round(p.confidence, 3)}


@app.get("/api/search", tags=["assistant"])
def search(
    q: str,
    request: Request,
    k: int = 4,
    session: dict[str, Any] | None = Depends(get_optional_session),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    tid = session["tenant_id"] if (session and session["tenant_id"] != "platform") else "klu"
    a = tm.get_assistant(tid)
    hits = a.store.search(q[:1000], k=max(1, min(k, 10)))
    return {
        "tenant_id": tid,
        "results": [{"id": h.document.id, "score": round(h.score, 3), "text": h.document.text} for h in hits],
    }


# --------------------------------------------------------------------------- #
# Multi-University Directory & New Institution Registration (Sections 1 & 6)
# --------------------------------------------------------------------------- #
@app.get("/api/universities", tags=["multi-university"])
def list_universities(request: Request) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    tenants = tm.db.list_tenants(active_only=True)
    cards = [_public_tenant_view(t, tm.db.get_connector(t["tenant_id"])) for t in tenants]
    return {"universities": cards}


@app.get("/api/universities/{tenant_id}", tags=["multi-university"])
def get_university_details(tenant_id: str, request: Request) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    tenant = tm.db.get_tenant(tenant_id)
    if not tenant or tenant["status"] != "active":
        raise HTTPException(404, "University not found or inactive")
    conn = tm.db.get_connector(tenant_id)
    data = _public_tenant_view(tenant, conn)
    data["erp_direct_auth_enabled"] = tm.erp_direct_auth_enabled
    data["security_notice"] = (
        f"Campus AI never stores {tenant['erp_name'] or 'ERP'} passwords or CAPTCHA responses. "
        "Sign in via Authorized Institutional SSO / Campus AI Directory, or use the secure redirect to the official ERP portal."
    )
    return data


@app.post("/api/institutions/register", status_code=201, tags=["multi-university"])
def register_institution(req: InstitutionRegistrationRequest, request: Request) -> dict:
    if "@" not in req.official_email or "." not in req.official_email.split("@")[-1]:
        raise HTTPException(422, "Please provide a valid official institutional email address")
    if req.has_erp and not req.erp_name.strip():
        raise HTTPException(422, "Please provide the ERP Name when existing ERP is selected")

    tm: TenantManager = request.app.state.tenant_manager
    created = tm.db.create_institution_request(req.model_dump())
    tm.db.log_event(
        "institution_registration_submitted",
        f"Registration request {created['reference_code']} from {req.institution_name} (has_erp={req.has_erp})",
        tenant_id="platform",
        actor_id=req.official_email,
        actor_role="applicant",
    )
    advisory = (
        "Your institution's ERP integration request has been submitted for Super Administrator review. "
        "Once approved, an isolated AI workspace and ERP synchronization connector will be provisioned."
        if req.has_erp
        else "Don't worry! Our platform team will review your requirements and contact your institution to explore "
        "an AI-enabled ERP & Campus Assistant onboarding plan. This is an administrator-reviewed service request."
    )
    return {
        "status": "submitted",
        "reference_code": created["reference_code"],
        "request_id": created["id"],
        "review_status": "pending",
        "message": advisory,
    }


# --------------------------------------------------------------------------- #
# Authorized Authentication & Verification (Section 2)
# --------------------------------------------------------------------------- #
@app.get("/api/auth/challenge", tags=["auth"])
def get_verification_challenge(request: Request) -> dict:
    """Issue a short-lived human verification code for the login UI."""
    tm: TenantManager = request.app.state.tenant_manager
    return tm.db.create_verification_challenge()


@app.post("/api/auth/{tenant_id}/login", tags=["auth"])
def tenant_login(tenant_id: str, req: LoginRequest, request: Request) -> dict:
    tm: TenantManager = request.app.state.tenant_manager

    # Allow 'platform' tenant_id specifically for Super Admin login
    if tenant_id != "platform":
        tenant = tm.db.get_tenant(tenant_id)
        if not tenant or tenant["status"] != "active":
            raise HTTPException(404, "Institution is not active or not registered")
    else:
        tenant = {"tenant_id": "platform", "name": "Campus AI Control Plane", "erp_url": ""}

    # 1. Explicit official portal redirect check when requested via 'erp_direct' channel
    if req.auth_channel == "erp_direct" and not tm.erp_direct_auth_enabled and not tm.erp_auth._external_erp_auth_url(tenant_id):
        raise HTTPException(
            status_code=409,
            detail={
                "redirect_required": True,
                "official_erp_url": tenant.get("erp_url") or "https://newerp.kluniversity.in/",
                "message": (
                    "External web portal redirect requested. Opening the official university ERP login page."
                ),
            },
        )

    # 2. Verify ephemeral CAPTCHA challenge (input is hashed & discarded immediately, never stored)
    if not tm.db.verify_and_consume_challenge(req.challenge_id, req.verification_code):
        raise HTTPException(status_code=400, detail="Invalid or expired verification code. Please refresh and try again.")

    # 3. Real-Time ERP Authentication & Live Profile Sync to MongoDB
    try:
        auth_result = tm.erp_auth.authenticate_realtime(
            tenant_id=tenant_id,
            tenant_name=tenant.get("short_name") or tenant.get("name") or tenant_id,
            username=req.username,
            password=req.password,
        )
    except PermissionError as exc:
        tm.db.log_event(
            "auth_failed",
            f"Rejected login attempt for '{req.username}' on '{tenant_id}': {exc}",
            tenant_id=tenant_id,
            actor_id=req.username,
            actor_role="anonymous",
            level="warn",
        )
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except RuntimeError as exc:
        tm.db.log_event(
            "erp_auth_gateway_error",
            str(exc),
            tenant_id=tenant_id,
            actor_id=req.username,
            actor_role="anonymous",
            level="error",
        )
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    user = auth_result["user"]
    profile = {
        "external_id": user["external_id"],
        "full_name": user["full_name"],
        "email": user["email"],
        "department": user["department"],
        "academic_year": user["academic_year"],
        "section": user["section"],
        "role": user["role"],
        "tenant_id": user["tenant_id"],
    }
    token = tm.db.create_session(
        user_id=user["id"],
        tenant_id=user["tenant_id"],
        external_id=user["external_id"],
        role=user["role"],
        auth_method=auth_result["auth_source"],
        profile=profile,
    )
    tm.db.log_event(
        "auth_success",
        f"Real-time login for {user['external_id']} ({user['role']}) via {auth_result['auth_source']}",
        tenant_id=user["tenant_id"],
        actor_id=user["external_id"],
        actor_role=user["role"],
    )
    # Simultaneously initialize/authenticate the student's ERP workspace in MongoDB (SSO)
    erp_live_synced = False
    if user["role"] in {"student", "faculty"} and user["tenant_id"] != "platform":
        tm.erp_portal.get_or_create_student_erp(user["tenant_id"], profile)
        live_payload = auth_result.get("live_erp_payload")
        if isinstance(live_payload, dict) and live_payload:
            try:
                tm.erp_portal.sync_live_erp_data(
                    tenant_id=user["tenant_id"],
                    profile=profile,
                    payload=live_payload,
                )
                erp_live_synced = True
                refreshed = tm.db.get_user(user["tenant_id"], user["external_id"])
                if refreshed:
                    profile = {
                        "external_id": refreshed["external_id"],
                        "full_name": refreshed["full_name"],
                        "email": refreshed["email"],
                        "department": refreshed["department"],
                        "academic_year": refreshed["academic_year"],
                        "section": refreshed["section"],
                        "role": refreshed["role"],
                        "tenant_id": refreshed["tenant_id"],
                    }
            except ValueError:
                pass

    return {
        "token": token,
        "user": profile,
        "auth_source": auth_result["auth_source"],
        "erp_sso_active": True,
        "realtime_synced": True,
        "erp_live_synced": erp_live_synced,
    }


class ERPBridgeLoginRequest(BaseModel):
    roll_no: str = Field(min_length=4, max_length=40)
    source_page: str = Field(default="klerp_bridge_login", max_length=120)
    student_profile: dict[str, Any] | None = None
    counsellor: str | None = None
    cgpa: float | None = None
    result_summary: dict[str, Any] | None = None
    exam_results: list[dict[str, Any]] | None = None
    sgpa_history: list[dict[str, Any]] | None = None
    attendance: list[dict[str, Any]] | None = None
    attendance_meta: dict[str, Any] | None = None
    timetable: list[dict[str, Any]] | None = None
    exams: list[dict[str, Any]] | None = None
    library: dict[str, Any] | None = None
    hostel: dict[str, Any] | None = None
    fee_orders: list[dict[str, Any]] | None = None
    fee_items: list[dict[str, Any]] | None = None


@app.post("/api/auth/{tenant_id}/erp-bridge-login", tags=["auth"])
def erp_bridge_login(tenant_id: str, req: ERPBridgeLoginRequest, request: Request) -> dict:
    """Sign in ANY roll number directly from an active KLERP browser session & sync live ERP records."""
    tm: TenantManager = request.app.state.tenant_manager
    tenant = tm.db.get_tenant(tenant_id)
    if not tenant or tenant["status"] != "active":
        raise HTTPException(404, "Institution is not active or not registered")

    try:
        auth_res = tm.erp_auth.authenticate_from_live_erp_bridge(
            tenant_id=tenant_id,
            tenant_name=tenant.get("short_name") or tenant.get("name") or tenant_id,
            roll_no=req.roll_no,
            student_profile=req.student_profile,
        )
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc

    user = auth_res["user"]
    profile = {
        "external_id": user["external_id"],
        "full_name": user["full_name"],
        "email": user["email"],
        "department": user["department"],
        "academic_year": user["academic_year"],
        "section": user["section"],
        "role": user["role"],
        "tenant_id": user["tenant_id"],
    }
    sync_payload = req.model_dump(exclude_none=True)
    sync_payload["detected_roll_no"] = user["external_id"]
    sync_out = tm.erp_portal.sync_live_erp_data(
        tenant_id=tenant_id,
        profile=profile,
        payload=sync_payload,
    )
    # Re-read fresh user after live ERP profile enrichment
    fresh_u = tm.db.get_user(tenant_id, user["external_id"]) or user
    profile = {
        "external_id": fresh_u["external_id"],
        "full_name": fresh_u["full_name"],
        "email": fresh_u["email"],
        "department": fresh_u["department"],
        "academic_year": fresh_u["academic_year"],
        "section": fresh_u["section"],
        "role": fresh_u["role"],
        "tenant_id": fresh_u["tenant_id"],
    }
    token = tm.db.create_session(
        user_id=fresh_u["id"],
        tenant_id=tenant_id,
        external_id=fresh_u["external_id"],
        role=fresh_u["role"],
        auth_method="klerp_live_browser_bridge",
        profile=profile,
    )
    tm.db.log_event(
        "erp_bridge_login_success",
        f"Live KLERP bridge login & sync for {fresh_u['external_id']} ({', '.join(sync_out['synced_sections'])})",
        tenant_id=tenant_id,
        actor_id=fresh_u["external_id"],
        actor_role=fresh_u["role"],
    )
    return {
        "token": token,
        "user": profile,
        "auth_source": "klerp_live_browser_bridge",
        "erp_sso_active": True,
        "realtime_synced": True,
        "synced_sections": sync_out["synced_sections"],
        "erp": sync_out["erp"],
    }


@app.post("/api/auth/{tenant_id}/sso-callback", tags=["auth"])
def sso_callback(tenant_id: str, req: SSOCallbackRequest, request: Request) -> dict:
    """Exchange a cryptographically signed OIDC/SSO identity assertion for a Campus AI session."""
    tm: TenantManager = request.app.state.tenant_manager
    tenant = tm.db.get_tenant(tenant_id)
    if not tenant or tenant["status"] != "active":
        raise HTTPException(404, "Institution is not active")

    try:
        claims = verify_sso_assertion(req.assertion, tm.sso_secret)
    except ValueError as exc:
        tm.db.log_event("sso_rejected", str(exc), tenant_id=tenant_id, level="warn")
        raise HTTPException(401, f"SSO verification failed: {exc}") from exc

    if claims.get("tenant_id") != tenant_id:
        raise HTTPException(403, "SSO assertion tenant mismatch")

    ext_id = str(claims.get("external_id") or claims.get("sub") or "").strip()
    full_name = str(claims.get("full_name") or claims.get("name") or "").strip()
    if not ext_id or not full_name:
        raise HTTPException(422, "SSO assertion missing required identity claims (external_id, full_name)")

    role = str(claims.get("role") or "student")
    if role not in {"student", "faculty", "tenant_admin"}:
        role = "student"

    tm.db.upsert_user(
        {
            "tenant_id": tenant_id,
            "external_id": ext_id,
            "role": role,
            "full_name": full_name,
            "email": str(claims.get("email") or ""),
            "department": str(claims.get("department") or ""),
            "academic_year": str(claims.get("academic_year") or ""),
            "section": str(claims.get("section") or ""),
            "password_hash": "",
            "active": 1,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
    )
    user = tm.db.get_user(tenant_id, ext_id)
    profile = {
        "external_id": ext_id,
        "full_name": full_name,
        "email": str(claims.get("email") or ""),
        "department": str(claims.get("department") or ""),
        "academic_year": str(claims.get("academic_year") or ""),
        "section": str(claims.get("section") or ""),
        "role": role,
        "tenant_id": tenant_id,
    }
    token = tm.db.create_session(
        user_id=user["id"],
        tenant_id=tenant_id,
        external_id=ext_id,
        role=role,
        auth_method="authorized_sso",
        profile=profile,
    )
    tm.db.log_event("sso_login_success", f"SSO login for {ext_id}", tenant_id=tenant_id, actor_id=ext_id, actor_role=role)
    return {"token": token, "user": profile}


def _live_user_profile(tm: TenantManager, session: dict[str, Any]) -> dict[str, Any]:
    """Always read the freshest user identity from MongoDB so live ERP sync updates appear immediately."""
    base = dict(session.get("profile") or {})
    tid = str(session.get("tenant_id") or base.get("tenant_id") or "")
    eid = str(session.get("external_id") or base.get("external_id") or "")
    if tid and eid:
        u = tm.db.get_user(tid, eid)
        if u:
            return {
                "external_id": u["external_id"],
                "full_name": u["full_name"],
                "email": u["email"],
                "department": u["department"],
                "academic_year": u["academic_year"],
                "section": u["section"],
                "role": u["role"],
                "tenant_id": u["tenant_id"],
            }
    return base


@app.get("/api/auth/me", tags=["auth"])
def auth_me(request: Request, session: dict[str, Any] = Depends(require_session)) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    tenant = tm.db.get_tenant(session["tenant_id"]) if session["tenant_id"] != "platform" else None
    conn = tm.db.get_connector(session["tenant_id"]) if tenant else None
    return {
        "user": _live_user_profile(tm, session),
        "auth_method": session["auth_method"],
        "university": _public_tenant_view(tenant, conn) if tenant else None,
    }


@app.post("/api/auth/logout", tags=["auth"])
def auth_logout(request: Request, authorization: str | None = Header(default=None)) -> dict:
    token = _extract_bearer(authorization)
    if token:
        request.app.state.tenant_manager.db.delete_session(token)
    return {"status": "logged_out"}


# --------------------------------------------------------------------------- #
# Tenant-Isolated Student Dashboard & AI Chat (Sections 3 & 8)
# --------------------------------------------------------------------------- #
@app.get("/api/tenants/{tenant_id}/dashboard", tags=["student-dashboard"])
def tenant_dashboard(
    tenant_id: str,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    tenant = tm.db.get_tenant(tenant_id)
    if not tenant or tenant["status"] != "active":
        raise HTTPException(404, "Institution is inactive or not found")

    conn = tm.db.get_connector(tenant_id) or {}
    erp_base = tenant["erp_url"] or tenant["website"]
    services = [
        {
            **svc,
            "erp_url": get_erp_module_url(tenant_id, svc["erp_module_id"], erp_base),
            "erp_quick_links": get_erp_module_quick_links(tenant_id, svc["erp_module_id"], erp_base),
        }
        for svc in STUDENT_SERVICES_CATALOG
    ]
    live_profile = _live_user_profile(tm, session)
    erp_rec = (
        tm.erp_portal.get_or_create_student_erp(tenant_id, live_profile)
        if live_profile.get("role") in {"student", "faculty"}
        else None
    )
    erp_summary = None
    if erp_rec:
        att_rows = [a for a in (erp_rec.get("attendance") or []) if float(a.get("conducted") or 0) > 0]
        avg_att = (
            round(sum(float(a["pct"]) for a in att_rows) / len(att_rows), 1)
            if att_rows
            else None
        )
        erp_summary = {
            "roll_no": erp_rec["external_id"],
            "cgpa": erp_rec.get("cgpa"),
            "sync_state": erp_rec.get("sync_state", "awaiting_live_erp_sync"),
            "live_synced_at": erp_rec.get("live_synced_at"),
            "pending_fee_inr": sum(int(i["due_inr"]) for i in (erp_rec.get("fee_items") or []) if i.get("status") == "PENDING"),
            "avg_attendance_pct": avg_att,
            "declared_courses_count": len(erp_rec.get("exam_results") or []),
        }
    daily_briefing = (
        tm.ai.build_daily_briefing(tenant_id, live_profile)
        if live_profile.get("role") in {"student", "faculty"}
        else None
    )
    return {
        "welcome_banner": f"Welcome to {tenant['short_name']} Campus AI",
        "university": _public_tenant_view(tenant, conn),
        "student": live_profile,
        "erp_summary": erp_summary,
        "daily_briefing": daily_briefing,
        "sync_health": {
            "status_indicator": conn.get("status_indicator", "GREEN"),
            "last_success_at": conn.get("last_success_at"),
            "indexed_documents": conn.get("indexed_documents", 0),
            "message": conn.get("kb_status_message", ""),
        },
        "services": services,
    }


class ERPFeePaymentRequest(BaseModel):
    item_id: str = Field(min_length=2, max_length=80)
    payment_method: str = Field(default="UPI / Campus ERP Gateway", max_length=80)


@app.get("/api/tenants/{tenant_id}/erp/portal", tags=["erp-portal"])
def get_erp_portal_workspace(
    tenant_id: str,
    request: Request,
    module: str = "fee_payments",
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    """Return the authenticated student's live ERP portal state from MongoDB (SSO — no second login)."""
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    tenant = tm.db.get_tenant(tenant_id)
    if not tenant:
        raise HTTPException(404, "Institution not found")
    live_profile = _live_user_profile(tm, session)
    erp_base = tenant.get("erp_url") or tenant.get("website") or ""
    erp_data = tm.erp_portal.get_or_create_student_erp(tenant_id, live_profile)
    sso_token = tm.erp_portal.build_sso_handoff_token(tenant_id, live_profile, module, tm.sso_secret)
    modules_payload = [
        {
            **m,
            "erp_url": get_erp_module_url(tenant_id, m["id"], erp_base),
            "quick_links": get_erp_module_quick_links(tenant_id, m["id"], erp_base),
        }
        for m in ERP_MODULES_SPEC
    ]
    return {
        "university": _public_tenant_view(tenant, tm.db.get_connector(tenant_id)),
        "active_module": module,
        "active_module_url": get_erp_module_url(tenant_id, module, erp_base),
        "active_module_quick_links": get_erp_module_quick_links(tenant_id, module, erp_base),
        "modules": modules_payload,
        "erp_sso_authenticated": True,
        "sso_handoff_token": sso_token,
        "erp": erp_data,
    }


@app.post("/api/tenants/{tenant_id}/erp/pay-fee", tags=["erp-portal"])
def pay_erp_fee(
    tenant_id: str,
    body: ERPFeePaymentRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    try:
        return tm.erp_portal.pay_fee_item(
            tenant_id=tenant_id,
            profile=session["profile"],
            item_id=body.item_id,
            payment_method=body.payment_method,
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


class ERPLiveSyncRequest(BaseModel):
    source_page: str = Field(default="klerp", max_length=120)
    detected_roll_no: str | None = Field(default=None, max_length=40)
    student_profile: dict[str, Any] | None = None
    counsellor: str | None = Field(default=None, max_length=160)
    cgpa: float | None = None
    result_summary: dict[str, Any] | None = None
    exam_results: list[dict[str, Any]] | None = None
    sgpa_history: list[dict[str, Any]] | None = None
    attendance: list[dict[str, Any]] | None = None
    attendance_meta: dict[str, Any] | None = None
    timetable: list[dict[str, Any]] | None = None
    exams: list[dict[str, Any]] | None = None
    library: dict[str, Any] | None = None
    hostel: dict[str, Any] | None = None
    fee_orders: list[dict[str, Any]] | None = None
    fee_items: list[dict[str, Any]] | None = None


class ERPRawParseSyncRequest(BaseModel):
    raw_content: str = Field(min_length=10, max_length=500_000)


@app.post("/api/tenants/{tenant_id}/erp/sync-live", tags=["erp-portal"])
def sync_live_erp_data(
    tenant_id: str,
    body: ERPLiveSyncRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    """Persist live KLERP page data (Attendance, Exam Results, CGPA, Timetable, Fees, Profile) for the active roll number."""
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    live_profile = _live_user_profile(tm, session)
    try:
        out = tm.erp_portal.sync_live_erp_data(
            tenant_id=tenant_id,
            profile=live_profile,
            payload=body.model_dump(exclude_none=True),
        )
        out["student"] = _live_user_profile(tm, session)
        return out
    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "roll_mismatch": True,
                "expected_roll_no": live_profile["external_id"],
                "detected_roll_no": body.detected_roll_no,
                "message": str(exc),
            },
        ) from exc


@app.post("/api/tenants/{tenant_id}/erp/parse-sync", tags=["erp-portal"])
def parse_and_sync_raw_erp_page(
    tenant_id: str,
    body: ERPRawParseSyncRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    """Parse pasted KLERP page text/HTML (Results, CGPA, Attendance, Profile) and sync to MongoDB in real time."""
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    parsed = parse_raw_klerp_content(body.raw_content)
    useful_keys = {"student_profile", "cgpa", "result_summary", "exam_results", "sgpa_history", "attendance"}
    if not any(k in parsed for k in useful_keys):
        raise HTTPException(
            400,
            "Could not detect KLERP grades, CGPA, attendance, or student profile fields in the pasted text. Copy the table/page from KLERP (Ctrl+A, Ctrl+C) and paste again.",
        )
    live_profile = _live_user_profile(tm, session)
    try:
        out = tm.erp_portal.sync_live_erp_data(
            tenant_id=tenant_id,
            profile=live_profile,
            payload=parsed,
        )
        out["student"] = _live_user_profile(tm, session)
        return out
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/tenants/{tenant_id}/erp/refresh", tags=["erp-portal"])
def refresh_realtime_erp_state(
    tenant_id: str,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    """Pull latest real-time ERP state (from authorized upstream API if configured + MongoDB live sync state)."""
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    live_profile = _live_user_profile(tm, session)
    upstream = tm.erp_auth.fetch_realtime_student_data(tenant_id, live_profile["external_id"])
    synced_sections: list[str] = []
    if isinstance(upstream, dict) and upstream:
        res = tm.erp_portal.sync_live_erp_data(tenant_id=tenant_id, profile=live_profile, payload=upstream)
        synced_sections = res.get("synced_sections", [])
        live_profile = _live_user_profile(tm, session)
    erp_data = tm.erp_portal.get_or_create_student_erp(tenant_id, live_profile)
    return {
        "student": live_profile,
        "erp": erp_data,
        "live_synced_at": erp_data.get("live_synced_at"),
        "sync_state": erp_data.get("sync_state", "awaiting_live_erp_sync"),
        "upstream_synced_sections": synced_sections,
    }


@app.post("/api/tenants/{tenant_id}/chat", tags=["student-dashboard"])
def tenant_chat(
    tenant_id: str,
    req: ChatRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    try:
        assistant = tm.get_assistant(tenant_id)
    except (KeyError, PermissionError) as exc:
        raise HTTPException(403, str(exc)) from exc

    resp = assistant.answer(req.question, [t.model_dump() for t in req.history])
    out = resp.to_dict()

    # Attach Single-Sign-On ERP module target, exact deep link & auto-redirect trigger
    tenant = tm.db.get_tenant(tenant_id) or {}
    erp_base = tenant.get("erp_url") or tenant.get("website") or ""
    target_mod, should_redirect = detect_erp_navigation_request(req.question, out["intent"])
    erp_mod_label = next((m["label"] for m in ERP_MODULES_SPEC if m["id"] == target_mod), "Fee Payments")
    out["erp_redirect_module"] = target_mod
    out["erp_redirect_label"] = erp_mod_label
    out["erp_direct_url"] = get_erp_module_url(tenant_id, target_mod, erp_base)
    out["erp_quick_links"] = get_erp_module_quick_links(tenant_id, target_mod, erp_base)
    out["auto_redirect_erp"] = should_redirect

    # Detect predictive / career / agentic AI skills OR personal ERP queries
    live_profile = _live_user_profile(tm, session)
    agentic_hit = tm.ai.try_handle_agentic_or_predictive_chat(tenant_id, live_profile, req.question)
    if agentic_hit is not None:
        out["answer"] = agentic_hit["answer"]
        out["grounded"] = True
        out["ai_skill"] = agentic_hit["ai_skill"]
        if agentic_hit.get("erp_module"):
            target_mod = agentic_hit["erp_module"]
            erp_mod_label = next((m["label"] for m in ERP_MODULES_SPEC if m["id"] == target_mod), erp_mod_label)
            out["erp_redirect_module"] = target_mod
            out["erp_redirect_label"] = erp_mod_label
            out["erp_direct_url"] = get_erp_module_url(tenant_id, target_mod, erp_base)
            out["erp_quick_links"] = get_erp_module_quick_links(tenant_id, target_mod, erp_base)
        if agentic_hit.get("agentic_ticket"):
            out["agentic_ticket"] = agentic_hit["agentic_ticket"]
        if agentic_hit.get("agentic_fee_proposal"):
            out["agentic_fee_proposal"] = agentic_hit["agentic_fee_proposal"]
            out["auto_redirect_erp"] = False

    personal_q = bool(
        re.search(
            r"\b(my\s+(cgpa|sgpa|grades?|results?|marks|attendance|fees?|dues|balance|timetable|schedule|counsellor|mentor|profile|roll|details|hall\s*ticket)|am\s+i\s+eligible|who\s+am\s+i)\b",
            req.question,
            re.I,
        )
    )
    if agentic_hit is None and (out["provider"] == "guardrail" or should_redirect or personal_q):
        erp_rec = tm.erp_portal.get_or_create_student_erp(tenant_id, live_profile)
        roll_id = live_profile["external_id"]
        stu_label = f"{live_profile['full_name']} ({roll_id})"
        sync_note = (
            f"[Live KLERP synced at {erp_rec['live_synced_at']}]"
            if erp_rec.get("live_synced_at")
            else "[Click '⚡ Sync Live KLERP' in the top card to pull your latest real-time KLERP tables]"
        )

        if re.search(r"\b(who\s+am\s+i|my\s+(profile|roll|details))\b", req.question, re.I):
            out["answer"] = (
                f"Active ERP Profile: {stu_label} · {live_profile['department']} · "
                f"{live_profile['academic_year']} · Section {live_profile['section']} · "
                f"Counsellor: {erp_rec.get('counsellor', 'Assigned Mentor')}. {sync_note}"
            )
            out["grounded"] = True
        elif target_mod == "fee_payments" or re.search(r"\bmy\s+(fees?|dues|balance)\b", req.question, re.I):
            pending_total = sum(int(i["due_inr"]) for i in erp_rec["fee_items"] if i["status"] == "PENDING")
            paid_total = sum(int(i["paid_inr"]) for i in erp_rec["fee_items"])
            out["answer"] = (
                f"ERP Fee Ledger for {stu_label}: Total Paid = Rs {paid_total:,}, "
                f"Compulsory Pending Balance = Rs {pending_total:,}. {sync_note} "
                f"{'Redirecting you straight to ERP Fee Payments…' if should_redirect else 'Click below to open ERP Fee Payments.'}"
            )
            out["grounded"] = True
        elif target_mod == "attendance" or re.search(r"\b(my\s+attendance|am\s+i\s+eligible)\b", req.question, re.I):
            att_valid = [a for a in erp_rec["attendance"] if float(a.get("conducted") or 0) > 0]
            if att_valid:
                avg_att = round(sum(float(a["pct"]) for a in att_valid) / len(att_valid), 1)
                per_subj = ", ".join(f"{a['code']}: {a['pct']}%" for a in att_valid[:6])
                out["answer"] = (
                    f"ERP Attendance Register for {stu_label}: Average = {avg_att}% across {len(att_valid)} courses "
                    f"({per_subj}). {sync_note}"
                )
            else:
                out["answer"] = (
                    f"No live subject attendance counts have been synced yet for {stu_label}. "
                    f"Click '⚡ Sync Live KLERP' (or open Attendance Register in KLERP) to sync your live attendance percentages in real time!"
                )
            out["grounded"] = True
        elif target_mod in {"cgpa", "exams"} and (
            out["provider"] == "guardrail"
            or should_redirect
            or re.search(r"\bmy\s+(cgpa|sgpa|grades?|results?|marks)\b", req.question, re.I)
        ):
            cgpa_val = erp_rec.get("cgpa")
            res_rows = erp_rec.get("exam_results") or []
            if cgpa_val is not None:
                sgpa_txt = ", ".join(f"{s['semester']}: {s['sgpa']}" for s in (erp_rec.get("sgpa_history") or []))
                out["answer"] = (
                    f"ERP Academic Record for {stu_label}: Cumulative CGPA = {cgpa_val}"
                    f"{f' ({sgpa_txt})' if sgpa_txt else ''}, with {len(res_rows)} declared courses. {sync_note}"
                )
            else:
                out["answer"] = (
                    f"CGPA & Semester Results for {stu_label} have not been pulled from KLERP yet. "
                    f"Click '⚡ Sync Live KLERP' to fetch Roll No {roll_id}'s live CGPA and course grades in real time!"
                )
            out["grounded"] = True
        elif should_redirect:
            out["answer"] = f"{out['answer']}\n\nRedirecting your active SSO session ({stu_label}) to ERP → {erp_mod_label}…"

    out["language"] = req.language
    if req.language in {"te", "hi"}:
        out["answer"] = localize_answer(
            out["answer"],
            req.language,
            intent=out.get("intent", ""),
            roll_no=live_profile.get("external_id", ""),
        )

    tm.db.record_chat_exchange(
        tenant_id=tenant_id,
        user_external_id=session["external_id"],
        question=req.question,
        response=out,
    )
    return out


# --------------------------------------------------------------------------- #
# AI Copilot Hub APIs — Suites 1, 2, 3 & 4 (Predictive, Career, Multimodal, Agentic)
# --------------------------------------------------------------------------- #
class MockInterviewAnswerRequest(BaseModel):
    qid: str = Field(min_length=2, max_length=60)
    answer_text: str = Field(min_length=5, max_length=4000)


class StudyPackBuildRequest(BaseModel):
    title: str = Field(default="Campus Circular / Study Notes", max_length=160)
    filename: str = Field(default="", max_length=160)
    raw_text: str = Field(default="", max_length=400_000)
    base64_data: str = Field(default="", max_length=2_000_000)


class AgenticActionRequest(BaseModel):
    action_type: str = Field(pattern="^(draft_counsellor_letter|raise_support_ticket)$")
    category: str = Field(default="Academic / Counselling", max_length=100)
    reason: str = Field(default="", max_length=1000)


class AdminPublishFAQRequest(BaseModel):
    question: str = Field(min_length=5, max_length=400)
    answer: str = Field(min_length=10, max_length=3000)
    category: str = Field(default="academics", max_length=80)


@app.get("/api/tenants/{tenant_id}/ai/predictions", tags=["ai-copilot"])
def get_ai_academic_predictions(
    tenant_id: str,
    request: Request,
    target_cgpa: float = 9.0,
    target_attendance_pct: float = 75.0,
    upcoming_credits: float | None = None,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    """Suite 1: Subject-wise Attendance Safe-Skip/Eligibility Calculator & Target CGPA Predictor."""
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    return tm.ai.analyze_academic_predictions(
        tenant_id,
        _live_user_profile(tm, session),
        target_cgpa=target_cgpa,
        target_attendance_pct=target_attendance_pct,
        upcoming_credits=upcoming_credits,
    )


@app.get("/api/tenants/{tenant_id}/ai/career", tags=["ai-copilot"])
def get_ai_career_copilot(
    tenant_id: str,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    """Suite 2: Live Transcript-to-Career Matcher, Placement Tier & Auto-Built ATS Resume."""
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    return tm.ai.analyze_career_and_placements(tenant_id, _live_user_profile(tm, session))


@app.get("/api/tenants/{tenant_id}/ai/mock-interview/question", tags=["ai-copilot"])
def get_ai_mock_interview_question(
    tenant_id: str,
    request: Request,
    track_id: str = "sde",
    index: int = 0,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    return tm.ai.get_mock_interview_question(track_id=track_id, index=index)


@app.post("/api/tenants/{tenant_id}/ai/mock-interview/evaluate", tags=["ai-copilot"])
def evaluate_ai_mock_interview(
    tenant_id: str,
    body: MockInterviewAnswerRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    return tm.ai.evaluate_mock_interview(
        tenant_id=tenant_id,
        profile=_live_user_profile(tm, session),
        qid=body.qid,
        answer_text=body.answer_text,
    )


@app.post("/api/tenants/{tenant_id}/ai/study-pack", tags=["ai-copilot"])
def create_ai_study_pack(
    tenant_id: str,
    body: StudyPackBuildRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    """Suite 3: Parse PDF/Text Circular, Syllabus or Notes into Summary, Deadlines, Flashcards & MCQ Quiz."""
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    try:
        return tm.ai.build_study_pack_from_document(
            tenant_id=tenant_id,
            profile=_live_user_profile(tm, session),
            title=body.title,
            filename=body.filename,
            raw_text=body.raw_text,
            base64_data=body.base64_data,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/tenants/{tenant_id}/ai/study-packs", tags=["ai-copilot"])
def list_ai_study_packs(
    tenant_id: str,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    return {"packs": tm.ai.list_study_packs(tenant_id, session["external_id"])}


@app.get("/api/tenants/{tenant_id}/ai/briefing", tags=["ai-copilot"])
def get_ai_daily_briefing(
    tenant_id: str,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    """Suite 4: Smart Daily AI Briefing + Recent Agentic ERP Tickets."""
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    return tm.ai.build_daily_briefing(tenant_id, _live_user_profile(tm, session))


@app.post("/api/tenants/{tenant_id}/ai/agentic-action", tags=["ai-copilot"])
def trigger_ai_agentic_action(
    tenant_id: str,
    body: AgenticActionRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    """Suite 4: Execute Agentic ERP Workflow (Counsellor Letter Drafter / Support Ticket Creator)."""
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    try:
        return tm.ai.execute_agentic_action(
            tenant_id=tenant_id,
            profile=_live_user_profile(tm, session),
            action_type=body.action_type,
            category=body.category,
            reason=body.reason,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/tenants/{tenant_id}/ai/tickets", tags=["ai-copilot"])
def list_ai_agentic_tickets(
    tenant_id: str,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    return {"tickets": tm.ai.list_student_tickets(tenant_id, session["external_id"])}


# --------------------------------------------------------------------------- #
# Suite 5: Admin AI Analytics, Knowledge-Gap Detector & 1-Click FAQ Publisher
# --------------------------------------------------------------------------- #
@app.get("/api/admin/tenants/{tenant_id}/ai/intelligence", tags=["ai-admin-intelligence"])
def get_tenant_admin_ai_intelligence(
    tenant_id: str,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_admin(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    return tm.ai.analyze_admin_intelligence(tenant_id=tenant_id)


@app.post("/api/admin/tenants/{tenant_id}/ai/publish-faq", tags=["ai-admin-intelligence"])
async def admin_publish_gap_faq(
    tenant_id: str,
    body: AdminPublishFAQRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    """1-Click Auto-Draft & Live Knowledge Base Publisher for detected student knowledge gaps."""
    require_tenant_admin(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    assistant = tm.get_assistant(tenant_id)
    doc_hash = hashlib.sha1(body.question.strip().lower().encode("utf-8")).hexdigest()[:10].upper()
    csv_payload = (
        "doc_id,category,question,answer,source_id,_deleted\n"
        f'AI-FAQ-{doc_hash},{body.category},"{body.question.replace(chr(34), chr(39))}","{body.answer.replace(chr(34), chr(39))}",AI-GAP-RESOLVER,false\n'
    )
    records = extract_records_from_bytes("ai_gap_faq.csv", csv_payload.encode("utf-8"), origin_prefix="ai_gap_faq")
    result = await asyncio.to_thread(
        tm.sync.run_sync,
        tenant_id=tenant_id,
        assistant=assistant,
        trigger_type="ai_faq_publish",
        uploaded_records=records,
        snapshot_mode=False,
        actor_id=session["external_id"],
        actor_role=session["role"],
    )
    return {"status": "PUBLISHED", "doc_id": f"AI-FAQ-{doc_hash}", "sync_result": result}


@app.get("/api/superadmin/ai/intelligence", tags=["ai-admin-intelligence"])
def get_superadmin_ai_intelligence(
    request: Request,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    return tm.ai.analyze_admin_intelligence(tenant_id=None)


@app.get("/api/tenants/{tenant_id}/chat/history", tags=["student-dashboard"])
def get_chat_history(
    tenant_id: str,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    items = tm.db.get_user_chat_history(tenant_id, session["external_id"])
    return {"tenant_id": tenant_id, "history": items}


@app.delete("/api/tenants/{tenant_id}/chat/history", tags=["student-dashboard"])
def clear_chat_history(
    tenant_id: str,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_member(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    tm.db.clear_user_chat_history(tenant_id, session["external_id"])
    return {"status": "cleared"}


# --------------------------------------------------------------------------- #
# ERP Synchronization Dashboard & Webhook APIs (Sections 4 & 5)
# --------------------------------------------------------------------------- #
@app.get("/api/admin/tenants/{tenant_id}/sync/status", tags=["erp-sync"])
def get_sync_status(
    tenant_id: str,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_admin(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    tenant = tm.db.get_tenant(tenant_id)
    if not tenant:
        raise HTTPException(404, "Tenant not found")
    conn = tm.db.get_connector(tenant_id) or {}
    runs = tm.db.list_sync_runs(tenant_id, limit=15)
    return {
        "tenant": _public_tenant_view(tenant, conn),
        "connector": conn,
        "history": runs,
        "supported_schedules": [
            {"value": "15m", "label": "Every 15 minutes"},
            {"value": "30m", "label": "Every 30 minutes"},
            {"value": "1h", "label": "Every 1 hour"},
            {"value": "6h", "label": "Every 6 hours"},
            {"value": "24h", "label": "Daily"},
            {"value": "manual", "label": "Manual only"},
        ],
        "webhook_endpoint": f"/api/webhooks/erp/{tenant_id}",
    }


@app.post("/api/admin/tenants/{tenant_id}/sync/run", tags=["erp-sync"])
async def trigger_sync(
    tenant_id: str,
    req: SyncRunTriggerRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_admin(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    try:
        assistant = tm.get_assistant(tenant_id)
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc

    result = await asyncio.to_thread(
        tm.sync.run_sync,
        tenant_id=tenant_id,
        assistant=assistant,
        trigger_type="rebuild" if req.rebuild else "manual",
        rebuild=req.rebuild,
        actor_id=session["external_id"],
        actor_role=session["role"],
    )
    return result


@app.post("/api/admin/tenants/{tenant_id}/sync/upload", tags=["erp-sync"])
async def upload_updated_dataset(
    tenant_id: str,
    req: DatasetUploadRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_admin(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    try:
        assistant = tm.get_assistant(tenant_id)
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc

    try:
        records = extract_records_from_bytes(
            req.filename,
            req.content.encode("utf-8"),
            origin_prefix=Path(req.filename).stem or "admin_upload",
        )
    except Exception as exc:
        # Record failed sync attempt & retain existing dataset!
        run_id = tm.db.start_sync_run(tenant_id, "upload", "admin_upload")
        prev = tm.db.get_connector(tenant_id) or {}
        fails = int(prev.get("failed_attempts") or 0) + 1
        warn = (
            f"Dataset upload rejected ({exc}). Retaining last verified knowledge base "
            f"({len(assistant.store.documents)} documents active)."
        )
        tm.db.finish_sync_run(
            run_id,
            status="failed",
            total_indexed=len(assistant.store.documents),
            warning_message=warn,
            error_message=str(exc),
        )
        tm.db.set_connector_sync_state(
            tenant_id,
            status_indicator="RED",
            kb_status_message=warn,
            failed_attempts=fails,
            last_error=str(exc),
        )
        tm.db.log_event(
            "dataset_upload_failed",
            warn,
            tenant_id=tenant_id,
            actor_id=session["external_id"],
            actor_role=session["role"],
            level="error",
        )
        raise HTTPException(400, detail={"message": warn, "retained_documents": len(assistant.store.documents)}) from exc

    result = await asyncio.to_thread(
        tm.sync.run_sync,
        tenant_id=tenant_id,
        assistant=assistant,
        trigger_type="upload",
        uploaded_records=records,
        snapshot_mode=req.snapshot_mode,
        actor_id=session["external_id"],
        actor_role=session["role"],
    )
    return result


@app.post("/api/admin/tenants/{tenant_id}/sync/schedule", tags=["erp-sync"])
def configure_sync_schedule(
    tenant_id: str,
    req: SyncScheduleUpdateRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_admin(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    if not tm.db.get_tenant(tenant_id):
        raise HTTPException(404, "Tenant not found")
    updated = tm.db.update_connector_config(tenant_id, req.model_dump())
    tm.db.log_event(
        "sync_schedule_updated",
        f"Connector={req.connector_type}, schedule={req.schedule_interval}",
        tenant_id=tenant_id,
        actor_id=session["external_id"],
        actor_role=session["role"],
    )
    return {"status": "updated", "connector": updated}


@app.get("/api/admin/tenants/{tenant_id}/sync/history", tags=["erp-sync"])
def get_sync_history(
    tenant_id: str,
    request: Request,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_admin(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    return {"tenant_id": tenant_id, "history": tm.db.list_sync_runs(tenant_id, limit=50)}


@app.get("/api/admin/tenants/{tenant_id}/kb/documents", tags=["erp-sync"])
def list_kb_docs(
    tenant_id: str,
    request: Request,
    limit: int = 100,
    session: dict[str, Any] = Depends(require_session),
) -> dict:
    require_tenant_admin(tenant_id, session)
    tm: TenantManager = request.app.state.tenant_manager
    docs = tm.db.list_active_kb_documents(tenant_id)
    return {"tenant_id": tenant_id, "total": len(docs), "documents": docs[: max(1, min(limit, 500))]}


@app.post("/api/webhooks/erp/{tenant_id}", tags=["erp-sync"])
async def erp_webhook(
    tenant_id: str,
    request: Request,
    x_campusai_signature: str | None = Header(default=None),
) -> dict:
    """Authorized webhook receiver for ERP change events (HMAC-SHA256 verified)."""
    tm: TenantManager = request.app.state.tenant_manager
    conn = tm.db.get_connector(tenant_id)
    if not conn or not conn.get("webhook_enabled"):
        raise HTTPException(403, "Webhook integration is disabled for this institution")

    raw_body = await request.body()
    secret_env = conn.get("webhook_secret_env") or "CAMPUS_AI_WEBHOOK_SECRET"
    secret = os.environ.get(secret_env, tm.webhook_secret)
    expected_sig = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    provided = (x_campusai_signature or "").removeprefix("sha256=").strip()
    if not provided or not hmac.compare_digest(provided, expected_sig):
        tm.db.log_event("webhook_auth_failed", "Invalid HMAC signature", tenant_id=tenant_id, level="error")
        raise HTTPException(401, "Invalid webhook HMAC signature")

    try:
        records = extract_records_from_bytes("webhook.json", raw_body, origin_prefix="webhook")
        assistant = tm.get_assistant(tenant_id)
    except Exception as exc:
        tm.db.log_event("webhook_payload_error", str(exc), tenant_id=tenant_id, level="error")
        raise HTTPException(400, str(exc)) from exc

    return await asyncio.to_thread(
        tm.sync.run_sync,
        tenant_id=tenant_id,
        assistant=assistant,
        trigger_type="webhook",
        uploaded_records=records,
        snapshot_mode=False,
        actor_id="erp_webhook",
        actor_role="webhook",
    )


# --------------------------------------------------------------------------- #
# Super Admin Multi-Institution Control Plane (Section 7)
# --------------------------------------------------------------------------- #
@app.get("/api/superadmin/overview", tags=["super-admin"])
def superadmin_overview(
    request: Request,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    metrics = tm.db.get_usage_metrics()
    institutions = [
        {**_public_tenant_view(t, tm.db.get_connector(t["tenant_id"])), "connector": tm.db.get_connector(t["tenant_id"])}
        for t in tm.db.list_tenants(active_only=False)
    ]
    requests_list = tm.db.list_institution_requests()
    recent_logs = tm.db.list_audit_logs(limit=40)
    errors = tm.db.list_audit_logs(level="error", limit=20)
    return {
        "metrics": metrics,
        "database": tm.db.get_database_health(),
        "institutions": institutions,
        "registration_requests": requests_list,
        "recent_activity": recent_logs,
        "integration_errors": errors,
    }


@app.get("/api/superadmin/requests", tags=["super-admin"])
def superadmin_list_requests(
    request: Request,
    status: str | None = None,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    return {"requests": tm.db.list_institution_requests(status=status)}


@app.post("/api/superadmin/requests/{req_id}/approve", tags=["super-admin"])
def superadmin_approve_request(
    req_id: int,
    body: ReviewDecisionRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    try:
        provisioned = tm.approve_and_provision_institution(
            req_id,
            reviewer_id=session["external_id"],
            review_notes=body.notes,
            custom_slug=body.custom_slug,
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"status": "approved", **provisioned}


@app.post("/api/superadmin/requests/{req_id}/reject", tags=["super-admin"])
def superadmin_reject_request(
    req_id: int,
    body: ReviewDecisionRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    req_row = tm.db.get_institution_request(req_id)
    if not req_row:
        raise HTTPException(404, "Registration request not found")
    tm.db.mark_institution_request(
        req_id,
        status="rejected",
        reviewed_by=session["external_id"],
        review_notes=body.notes or "Request declined after administrative review.",
    )
    tm.db.log_event(
        "institution_rejected",
        f"Rejected registration request #{req_id} ({req_row['institution_name']})",
        tenant_id="platform",
        actor_id=session["external_id"],
        actor_role="super_admin",
        level="warn",
    )
    return {"status": "rejected", "request_id": req_id}


@app.post("/api/superadmin/tenants/{tenant_id}/status", tags=["super-admin"])
def superadmin_set_tenant_status(
    tenant_id: str,
    body: TenantStatusUpdateRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    if not tm.db.set_tenant_status(tenant_id, body.status):
        raise HTTPException(404, "Tenant not found")
    tm.db.log_event(
        "tenant_status_changed",
        f"Set institution '{tenant_id}' status to {body.status}",
        tenant_id=tenant_id,
        actor_id=session["external_id"],
        actor_role="super_admin",
    )
    return {"tenant_id": tenant_id, "status": body.status}


@app.get("/api/superadmin/logs", tags=["super-admin"])
def superadmin_logs(
    request: Request,
    tenant_id: str | None = None,
    level: str | None = None,
    limit: int = 100,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    return {"logs": tm.db.list_audit_logs(tenant_id=tenant_id, level=level, limit=min(limit, 500))}


class SnapshotRestoreRequest(BaseModel):
    snapshot: dict[str, Any]
    merge: bool = True


@app.get("/api/superadmin/database/status", tags=["mongodb-persistence"])
def superadmin_database_status(
    request: Request,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    return tm.db.get_database_health()


@app.post("/api/superadmin/database/backup", tags=["mongodb-persistence"])
def superadmin_database_backup(
    request: Request,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    res = tm.db.backup_to_s3()
    tm.db.log_event(
        "mongodb_cloud_backup",
        f"Snapshot saved ({res['status']})",
        tenant_id="platform",
        actor_id=session["external_id"],
        actor_role="super_admin",
    )
    return res


@app.get("/api/superadmin/database/export", tags=["mongodb-persistence"])
def superadmin_database_export(
    request: Request,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    return tm.db.export_full_snapshot()


@app.post("/api/superadmin/database/restore", tags=["mongodb-persistence"])
def superadmin_database_restore(
    body: SnapshotRestoreRequest,
    request: Request,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    tm: TenantManager = request.app.state.tenant_manager
    restored = tm.db.import_full_snapshot(body.snapshot, merge=body.merge)
    for t in tm.db.list_tenants(active_only=False):
        try:
            tm._load_tenant_assistant(t)
        except Exception as exc:
            log.warning("Could not reload tenant '%s' after restore: %s", t["tenant_id"], exc)
    tm.db.log_event(
        "mongodb_snapshot_restored",
        f"Restored collections: {restored}",
        tenant_id="platform",
        actor_id=session["external_id"],
        actor_role="super_admin",
    )
    return {"status": "restored", "restored_counts": restored}


@app.get("/api/superadmin/database/collections/{collection_name}", tags=["mongodb-persistence"])
def superadmin_browse_collection(
    collection_name: str,
    request: Request,
    tenant_id: str | None = None,
    limit: int = 50,
    session: dict[str, Any] = Depends(require_super_admin),
) -> dict:
    allowed = {
        "tenants",
        "users",
        "erp_student_records",
        "erp_fee_transactions",
        "erp_support_tickets",
        "ai_study_packs",
        "ai_mock_interviews",
        "erp_connectors",
        "kb_documents",
        "sync_runs",
        "institution_requests",
        "chat_history",
        "audit_logs",
    }
    if collection_name not in allowed:
        raise HTTPException(400, f"Collection must be one of {sorted(allowed)}")
    tm: TenantManager = request.app.state.tenant_manager
    query: dict[str, Any] = {}
    if tenant_id:
        query["tenant_id"] = tenant_id
    col = tm.db._db[collection_name]
    total = int(col.count_documents(query))
    docs = []
    for raw in col.find(query).limit(max(1, min(limit, 200))):
        item = dict(raw)
        item.pop("_id", None)
        item.pop("password_hash", None)
        item.pop("external_id_lower", None)
        docs.append(item)
    return {
        "database": tm.db.db_name,
        "collection": collection_name,
        "tenant_filter": tenant_id,
        "total_matching": total,
        "documents": docs,
    }


# --------------------------------------------------------------------------- #
# Frontend Entry Point & Static Assets
# --------------------------------------------------------------------------- #
@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
