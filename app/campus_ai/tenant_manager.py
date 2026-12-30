"""Multi-Tenant Assistant Orchestrator backed by MongoDB (Zero Data Loss).

Guarantees strict tenant isolation & full durability:
  KL University  -> KL ERP  -> MongoDB (tid='klu')  -> KL Vector KB  -> KL AI Assistant
  University B   -> B ERP   -> MongoDB (tid='unib') -> B Vector KB   -> B AI Assistant
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import logging
import os
import re
import secrets
import threading
from dataclasses import replace
from pathlib import Path
from typing import Any

from .ai_intelligence import CampusAIIntelligenceService
from .config import Settings, get_settings
from .embeddings import make_embedder
from .erp_portal import ERPPortalService
from .erp_realtime import ERPRealtimeAuthService
from .intent import load_or_train
from .knowledge import Document
from .llm import make_llm
from .mongo_store import MongoBackedPlatformDB
from .platform_db import (
    default_credential,
    hash_password,
    utc_iso,
)
from .rag import CampusAssistant
from .sync_engine import ERPSyncService
from .vectorstore import VectorStore

log = logging.getLogger(__name__)


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug[:24] or f"uni-{secrets.token_hex(3)}"


def _mongo_docs_fingerprint(rows: list[dict[str, Any]]) -> str:
    h = hashlib.sha256()
    for r in rows:
        h.update(f"{r['doc_id']}:{r.get('updated_at', '')}:{len(r.get('text', ''))}|".encode("utf-8"))
    return h.hexdigest()[:16]


class TenantManager:
    """Holds isolated CampusAssistant instances hydrated from MongoDB."""

    def __init__(self, settings: Settings | None = None, db_path: Path | None = None) -> None:
        self.settings = settings or get_settings()
        base_artifacts = self.settings.index_dir.parent
        resolved_wal = db_path or Path(os.environ.get("PLATFORM_DB_PATH", str(base_artifacts / "platform.db")))
        self.tenants_root = Path(os.environ.get("TENANTS_ROOT_DIR", str(base_artifacts / "tenants")))

        # Primary persistence: MongoDB + Local WAL + Optional AWS S3 Cloud Backup
        self.db = MongoBackedPlatformDB(wal_db_path=resolved_wal)
        self.erp_auth = ERPRealtimeAuthService(self.db)
        self.erp_portal = ERPPortalService(self.db)
        self.ai = CampusAIIntelligenceService(self.db, self.erp_portal)
        self.sync = ERPSyncService(self.db)  # type: ignore[arg-type]
        self._assistants: dict[str, CampusAssistant] = {}
        self._lock = threading.RLock()
        self._scheduler_task: asyncio.Task | None = None
        self.sso_secret = default_credential("CAMPUS_AI_SSO_SECRET", "campus-ai-local-sso-dev-secret-change-me")
        self.webhook_secret = default_credential("CAMPUS_AI_WEBHOOK_SECRET", "campus-ai-local-webhook-dev-secret")
        self.erp_direct_auth_enabled = os.environ.get("ERP_DIRECT_AUTH_ENABLED", "false").lower() == "true"

        self._bootstrap_defaults()

    # -------------------------------------------------------------- bootstrap
    def _bootstrap_defaults(self) -> None:
        now = utc_iso()
        # 1. Seed KL University in MongoDB (preserving any existing status/settings)
        klu_record = {
            "tenant_id": "klu",
            "name": "KL University (KLEF)",
            "short_name": "KL University",
            "institution_type": "Deemed to be University (UGC Category I)",
            "location": "Vaddeswaram, Vijayawada & Hyderabad",
            "city": "Vaddeswaram / Vijayawada",
            "state": "Andhra Pradesh",
            "country": "India",
            "website": "https://www.kluniversity.in",
            "logo_text": "KLU",
            "theme_primary": "#0e76bc",
            "theme_secondary": "#c8102e",
            "erp_available": 1,
            "erp_name": "KLERP",
            "erp_url": "https://newerp.kluniversity.in/",
            "forgot_pwd_url": "https://newerp.kluniversity.in/",
            "parent_reg_url": "https://newerp.kluniversity.in/",
            "mfa_reg_url": "https://newerp.kluniversity.in/",
            "auth_mode": "authorized_sso_or_erp_redirect",
            "status": "active",
            "data_dir": str(self.settings.data_dir),
            "index_dir": str(self.settings.index_dir),
            "created_at": now,
        }
        self.db.upsert_tenant(klu_record)

        # 2. Seed authorized Campus AI directory accounts in MongoDB
        student_pin = default_credential("CAMPUS_AI_DIRECTORY_PIN", "CampusAI@2026")
        klu_admin_pass = default_credential("CAMPUS_AI_KLU_ADMIN_PASSWORD", "KluAdmin@2026")
        super_admin_pass = default_credential("CAMPUS_AI_SUPER_ADMIN_PASSWORD", "SuperAdmin@2026")

        seed_users = [
            {
                "tenant_id": "klu",
                "external_id": "2520030341",
                "role": "student",
                "full_name": "VG Shanmukhasai",
                "email": "2520030341@kluniversity.in",
                "department": "Computer Science and Engineering",
                "academic_year": "2026-27 (B.Tech II Year)",
                "section": "CSE-S1",
                "password_hash": hash_password(student_pin),
                "active": 1,
                "created_at": now,
            },
            {
                "tenant_id": "klu",
                "external_id": "2520030468",
                "role": "student",
                "full_name": "K. Rahul",
                "email": "2520030468@kluniversity.in",
                "department": "Computer Science and Engineering",
                "academic_year": "2026-27 (B.Tech II Year)",
                "section": "CSE-S1",
                "password_hash": hash_password(student_pin),
                "active": 1,
                "created_at": now,
            },
            {
                "tenant_id": "klu",
                "external_id": "2520030306",
                "role": "student",
                "full_name": "Ch Sahasra Gayathri",
                "email": "2520030306@kluniversity.in",
                "department": "Computer Science and Engineering",
                "academic_year": "2026-27 (B.Tech II Year)",
                "section": "CSE-S2",
                "password_hash": hash_password(student_pin),
                "active": 1,
                "created_at": now,
            },
            {
                "tenant_id": "klu",
                "external_id": "klu_admin",
                "role": "tenant_admin",
                "full_name": "KL University ERP Sync Admin",
                "email": "erp.sync@kluniversity.in",
                "department": "IT & Platform Operations",
                "academic_year": "2026-27",
                "section": "Admin",
                "password_hash": hash_password(klu_admin_pass),
                "active": 1,
                "created_at": now,
            },
            {
                "tenant_id": "platform",
                "external_id": "super_admin",
                "role": "super_admin",
                "full_name": "Campus AI Super Administrator",
                "email": "admin@campusai.platform",
                "department": "Multi-University Cloud Control Plane",
                "academic_year": "2026-27",
                "section": "Global",
                "password_hash": hash_password(super_admin_pass),
                "active": 1,
                "created_at": now,
            },
        ]
        for u in seed_users:
            if not self.db.get_user(u["tenant_id"], u["external_id"]):
                self.db.upsert_user(u)

        # 3. Hydrate EVERY registered university from MongoDB (zero data loss across container restarts!)
        for t in self.db.list_tenants(active_only=False):
            try:
                self._load_tenant_assistant(t)
            except Exception as exc:
                log.warning("Deferred loading assistant for tenant '%s': %s", t["tenant_id"], exc)

    def _load_tenant_assistant(self, tenant: dict[str, Any]) -> CampusAssistant:
        tid = tenant["tenant_id"]
        with self._lock:
            if tid in self._assistants:
                return self._assistants[tid]

            data_dir = Path(tenant["data_dir"])
            index_dir = Path(tenant["index_dir"])
            index_dir.mkdir(parents=True, exist_ok=True)

            tenant_settings = replace(
                self.settings,
                data_dir=data_dir,
                index_dir=index_dir,
                knowledge_s3_uri=self.settings.knowledge_s3_uri if tid == "klu" else "",
            )

            # Check if MongoDB already holds the authoritative kb_documents for this tenant!
            mongo_rows = self.db.list_active_kb_documents(tid)
            if mongo_rows:
                fp = _mongo_docs_fingerprint(mongo_rows)
                store: VectorStore | None = None
                meta_file = index_dir / "meta.json"
                if meta_file.exists():
                    try:
                        meta = json.loads(meta_file.read_text(encoding="utf-8"))
                        if meta.get("provider") == tenant_settings.embeddings_provider and meta.get("fingerprint") == fp:
                            store = VectorStore.load(index_dir, tenant_settings)
                    except Exception:
                        store = None

                if store is None:
                    docs = [
                        Document(
                            id=r["doc_id"],
                            text=r["text"],
                            category=r["category"],
                            source_id=r.get("source_id", "-"),
                            confidence=r.get("confidence", "high"),
                        )
                        for r in mongo_rows
                    ]
                    embedder = make_embedder(
                        tenant_settings.embeddings_provider,
                        model_id=tenant_settings.bedrock_embed_model_id,
                        region=tenant_settings.bedrock_region,
                    )
                    log.info("Reconstructing %s VectorStore from MongoDB (%d docs, tenant='%s')", embedder.name, len(docs), tid)
                    store = VectorStore.build(docs, embedder)
                    try:
                        store.save(index_dir, fp)
                    except Exception:
                        pass

                classifier = load_or_train(data_dir, index_dir)
                llm = make_llm(
                    tenant_settings.llm_provider,
                    model_id=tenant_settings.bedrock_llm_model_id,
                    region=tenant_settings.bedrock_region,
                    max_tokens=tenant_settings.max_tokens,
                    temperature=tenant_settings.temperature,
                )
                assistant = CampusAssistant(
                    tenant_settings,
                    store,
                    classifier,
                    llm,
                    tenant_id=tid,
                    university_name=tenant["short_name"] or tenant["name"],
                    erp_name=tenant["erp_name"] or f"{tenant['short_name']} ERP",
                    erp_url=tenant["erp_url"] or tenant["website"],
                    website=tenant["website"],
                )
                self.db.ensure_connector(tid, erp_name=tenant["erp_name"] or f"{tenant['short_name']} Dataset Connector")
                self.db.set_connector_sync_state(tid, indexed_documents=len(store.documents))
            else:
                # First-ever initialization from seed CSVs -> immediately persisted into MongoDB!
                assistant = CampusAssistant.from_settings(
                    tenant_settings,
                    tenant_id=tid,
                    university_name=tenant["short_name"] or tenant["name"],
                    erp_name=tenant["erp_name"] or f"{tenant['short_name']} ERP",
                    erp_url=tenant["erp_url"] or tenant["website"],
                    website=tenant["website"],
                )
                self.sync.seed_ledger_from_assistant(
                    tid,
                    assistant,
                    erp_name=tenant["erp_name"] or f"{tenant['short_name']} Dataset Connector",
                )

            self._assistants[tid] = assistant
            return assistant

    def get_assistant(self, tenant_id: str) -> CampusAssistant:
        tenant = self.db.get_tenant(tenant_id)
        if not tenant:
            raise KeyError(f"Institution '{tenant_id}' not found")
        if tenant["status"] != "active":
            raise PermissionError(f"Institution '{tenant['name']}' is currently inactive")
        return self._load_tenant_assistant(tenant)

    # ------------------------------------------ new institution provisioning
    def approve_and_provision_institution(
        self,
        req_id: int,
        *,
        reviewer_id: str,
        review_notes: str = "",
        custom_slug: str = "",
    ) -> dict[str, Any]:
        req = self.db.get_institution_request(req_id)
        if not req:
            raise KeyError(f"Registration request #{req_id} not found")
        if req["status"] == "approved" and req.get("provisioned_tenant"):
            raise ValueError(f"Request #{req_id} is already approved ({req['provisioned_tenant']})")

        base_slug = _slugify(custom_slug or req["institution_name"])
        slug = base_slug
        suffix = 2
        while self.db.get_tenant(slug) is not None or slug == "platform":
            slug = f"{base_slug[:20]}-{suffix}"
            suffix += 1

        t_dir = self.tenants_root / slug
        data_dir = t_dir / "data"
        index_dir = t_dir / "index"
        data_dir.mkdir(parents=True, exist_ok=True)
        index_dir.mkdir(parents=True, exist_ok=True)

        erp_avail = bool(req["has_erp"])
        erp_name = req["erp_name"] or (f"{req['institution_name']} ERP" if erp_avail else "Campus AI Managed Portal")
        erp_url = req["erp_website"] or req["website"]
        location = ", ".join(part for part in (req["city"], req["state"], req["country"]) if part)

        self._write_initial_tenant_kb(
            data_dir=data_dir,
            name=req["institution_name"],
            inst_type=req["institution_type"],
            location=location,
            website=req["website"],
            email=req["official_email"],
            phone=req["phone_number"],
            erp_available=erp_avail,
            erp_name=erp_name,
            erp_url=erp_url,
        )

        words = [w[0].upper() for w in re.findall(r"[A-Za-z0-9]+", req["institution_name"]) if w.lower() not in {"of", "and", "the", "for"}]
        logo_text = "".join(words[:4]) or slug[:3].upper()

        now = utc_iso()
        tenant_row = {
            "tenant_id": slug,
            "name": req["institution_name"],
            "short_name": req["institution_name"],
            "institution_type": req["institution_type"],
            "location": location,
            "city": req["city"],
            "state": req["state"],
            "country": req["country"],
            "website": req["website"],
            "logo_text": logo_text,
            "theme_primary": "#1d4ed8",
            "theme_secondary": "#0f766e",
            "erp_available": 1 if erp_avail else 0,
            "erp_name": erp_name,
            "erp_url": erp_url,
            "forgot_pwd_url": erp_url,
            "parent_reg_url": erp_url,
            "mfa_reg_url": erp_url,
            "auth_mode": "authorized_sso_or_erp_redirect",
            "status": "active",
            "data_dir": str(data_dir),
            "index_dir": str(index_dir),
            "created_at": now,
        }
        self.db.upsert_tenant(tenant_row)

        admin_username = f"{slug}_admin"
        default_admin_pw = default_credential("CAMPUS_AI_NEW_TENANT_ADMIN_PASSWORD", "TenantAdmin@2026")
        student_pin = default_credential("CAMPUS_AI_DIRECTORY_PIN", "CampusAI@2026")
        sample_student_id = f"{logo_text}2026001"

        self.db.upsert_user(
            {
                "tenant_id": slug,
                "external_id": admin_username,
                "role": "tenant_admin",
                "full_name": f"{req['contact_person']} ({req['institution_name']} Admin)",
                "email": req["official_email"],
                "department": "ERP & AI Administration",
                "academic_year": "2026-27",
                "section": "Admin",
                "password_hash": hash_password(default_admin_pw),
                "active": 1,
                "created_at": now,
            }
        )
        self.db.upsert_user(
            {
                "tenant_id": slug,
                "external_id": sample_student_id,
                "role": "student",
                "full_name": f"Verified Student ({req['institution_name']})",
                "email": f"student@{slug}.edu",
                "department": "General Studies & Engineering",
                "academic_year": "2026-27",
                "section": "A",
                "password_hash": hash_password(student_pin),
                "active": 1,
                "created_at": now,
            }
        )

        assistant = self._load_tenant_assistant(tenant_row)
        if req.get("erp_website") and "api" in (req.get("api_availability") or "").lower():
            self.db.update_connector_config(slug, {"erp_name": erp_name, "schedule_interval": "1h"})

        self.db.mark_institution_request(
            req_id,
            status="approved",
            reviewed_by=reviewer_id,
            review_notes=review_notes or "Approved and provisioned isolated MongoDB tenant workspace.",
            provisioned_tenant=slug,
        )
        self.db.log_event(
            "institution_approved",
            f"Provisioned isolated MongoDB tenant '{slug}' for {req['institution_name']} ({len(assistant.store.documents)} baseline docs)",
            tenant_id=slug,
            actor_id=reviewer_id,
            actor_role="super_admin",
        )
        return {
            "tenant": tenant_row,
            "provisioned_admin_id": admin_username,
            "provisioned_sample_student_id": sample_student_id,
            "indexed_documents": len(assistant.store.documents),
        }

    @staticmethod
    def _write_initial_tenant_kb(
        *,
        data_dir: Path,
        name: str,
        inst_type: str,
        location: str,
        website: str,
        email: str,
        phone: str,
        erp_available: bool,
        erp_name: str,
        erp_url: str,
    ) -> None:
        chunks_file = data_dir / "rag_chunks.csv"
        sources_file = data_dir / "sources.csv"
        erp_desc = (
            f"{name} uses {erp_name} ({erp_url}) for student academic services, attendance, and fee payments."
            if erp_available
            else f"{name} is onboarding with Campus AI's managed institutional knowledge workspace ({website})."
        )
        rows = [
            ("C0001", "general", f"Q: What is {name}?\nA: {name} is a {inst_type} located in {location}. Official website: {website}.", "S01"),
            ("C0002", "general", f"Q: Where is {name} located?\nA: {name} is located in {location}.", "S01"),
            ("C0003", "general", f"Q: How can I contact {name}?\nA: You can contact {name} via official email {email}, phone {phone}, or visit {website}.", "S01"),
            ("C0004", "erp", f"Q: What ERP system does {name} use?\nA: {erp_desc}", "S01"),
            ("C0005", "admissions", f"Q: How do I enquire about admissions at {name}?\nA: For admissions at {name}, please check {website} or reach out to {email} ({phone}). Upload the official admissions dataset in the ERP Sync Dashboard for detailed branch-wise fees.", "S01"),
        ]
        with chunks_file.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["chunk_id", "category", "text", "source_id"])
            writer.writerows(rows)

        with sources_file.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(["source_id", "description", "url", "type", "academic_year"])
            writer.writerow(["S01", f"{name} Official Institutional Profile", website, "official", "2026-27"])

    # ------------------------------------------------- background sync loop
    async def start_scheduler(self, poll_seconds: int = 30) -> None:
        if self._scheduler_task is None:
            self._scheduler_task = asyncio.create_task(self._scheduler_loop(poll_seconds))

    async def stop_scheduler(self) -> None:
        if self._scheduler_task is not None:
            self._scheduler_task.cancel()
            try:
                await self._scheduler_task
            except asyncio.CancelledError:
                pass
            self._scheduler_task = None

    async def _scheduler_loop(self, poll_seconds: int) -> None:
        while True:
            try:
                await asyncio.sleep(poll_seconds)
                due = self.db.due_scheduled_tenants()
                for tid in due:
                    try:
                        assistant = self.get_assistant(tid)
                        await asyncio.to_thread(
                            self.sync.run_sync,
                            tenant_id=tid,
                            assistant=assistant,
                            trigger_type="scheduled",
                            actor_id="scheduler",
                            actor_role="system",
                        )
                    except Exception as exc:
                        log.warning("Scheduled sync error for %s: %s", tid, exc)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.warning("Sync scheduler loop error: %s", exc)
