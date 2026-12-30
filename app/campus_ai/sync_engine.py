"""Centralized Multi-Tenant ERP Data Synchronization Service.

Pipeline stages:
  1. ERP SYSTEM
  2. DATA CONNECTOR       (authorized_api | scheduled_export | admin_upload | authorized_db | webhook)
  3. DATA EXTRACTION      (CSV / JSON / Markdown / SQL SELECT / REST JSON)
  4. CHANGE DETECTION     (SHA-256 content diff -> added, updated, deleted, unchanged)
  5. DATA CLEANING        (whitespace, control chars, schema normalization)
  6. EMBEDDING GENERATION (embeds ONLY added + updated documents)
  7. VECTOR DB UPDATE     (incremental delta update or full rebuild + disk persistence)
  8. UPDATED AI KB        (atomic hot-swap into tenant's CampusAssistant; retains last good snapshot on failure)
"""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import sqlite3
import time
import urllib.request
from pathlib import Path
from typing import Any

from .embeddings import make_embedder
from .intent import IntentClassifier
from .knowledge import Document, clean_text, load_documents, load_sources, normalize_record_to_document, read_csv
from .platform_db import SCHEDULE_SECONDS, PlatformDB, sha256_hex, utc_iso
from .rag import CampusAssistant
from .vectorstore import VectorStore, data_fingerprint

log = logging.getLogger(__name__)


def _doc_hash(doc: Document) -> str:
    return sha256_hex(f"{doc.category}|{doc.source_id}|{doc.text}")


def extract_records_from_bytes(filename: str, raw_bytes: bytes, origin_prefix: str = "upload") -> list[tuple[Document, bool]]:
    """Stage 3 & 5: Extract and clean records from CSV, JSON, or Markdown/Text bytes."""
    if not raw_bytes or not raw_bytes.strip():
        raise ValueError("Uploaded dataset is empty")

    ext = Path(filename or "dataset.csv").suffix.lower()
    text_data = raw_bytes.decode("utf-8-sig")
    extracted: list[tuple[Document, bool]] = []

    if ext == ".json":
        payload = json.loads(text_data)
        if isinstance(payload, dict):
            rows = payload.get("records") or payload.get("data") or payload.get("items")
            if not isinstance(rows, list):
                raise ValueError("JSON object must contain a 'records', 'data', or 'items' list")
        elif isinstance(payload, list):
            rows = payload
        else:
            raise ValueError("Unsupported JSON payload structure")
        for i, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                continue
            doc, is_del = normalize_record_to_document(row, default_prefix=origin_prefix, idx=i)
            if doc:
                extracted.append((doc, is_del))

    elif ext in {".md", ".txt"}:
        # Split markdown by headings (## ) or blank-line paragraphs into chunks
        blocks = [b.strip() for b in text_data.replace("\r\n", "\n").split("\n## ") if b.strip()]
        for i, blk in enumerate(blocks, start=1):
            lines = blk.split("\n", 1)
            title = clean_text(lines[0].lstrip("# "))
            body = clean_text(lines[1]) if len(lines) > 1 else title
            if body:
                doc = Document(
                    id=f"{origin_prefix}#md{i:03d}",
                    text=f"Q: {title}\nA: {body}" if len(lines) > 1 else body,
                    category="general",
                    source_id="ADMIN-DOC",
                )
                extracted.append((doc, False))

    else:
        # Default CSV parser
        reader = csv.DictReader(io.StringIO(text_data))
        if not reader.fieldnames:
            raise ValueError("CSV file has no header row")
        for i, row in enumerate(reader, start=1):
            cleaned_row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
            doc, is_del = normalize_record_to_document(cleaned_row, default_prefix=origin_prefix, idx=i)
            if doc:
                extracted.append((doc, is_del))

    if not extracted:
        raise ValueError(f"No valid knowledge records found in '{filename}'")
    return extracted


class ERPSyncService:
    """Executes authorized ERP data synchronization and incremental vector indexing."""

    def __init__(self, db: PlatformDB) -> None:
        self.db = db

    # ------------------------------------------------- initial ledger seeding
    def seed_ledger_from_assistant(self, tenant_id: str, assistant: CampusAssistant, erp_name: str) -> None:
        """Ensure kb_documents reflects the initial verified dataset on first boot."""
        self.db.ensure_connector(tenant_id, erp_name=erp_name, schedule_interval="6h")
        existing = self.db.get_kb_ledger(tenant_id)
        if existing:
            active_count = sum(1 for r in existing.values() if not r["is_deleted"])
            self.db.set_connector_sync_state(tenant_id, indexed_documents=active_count)
            return

        upserts = [
            {
                "doc_id": d.id,
                "category": d.category,
                "text": d.text,
                "content_hash": _doc_hash(d),
                "source_id": d.source_id,
                "confidence": d.confidence,
                "origin": "initial_seed",
            }
            for d in assistant.store.documents
        ]
        self.db.apply_kb_ledger_changes(tenant_id, upserts, [], replace_all=True)
        now = utc_iso()
        run_id = self.db.start_sync_run(tenant_id, "bootstrap", "initial_seed")
        self.db.finish_sync_run(
            run_id,
            status="success",
            total_indexed=len(upserts),
            added=len(upserts),
            updated=0,
            deleted=0,
            unchanged=0,
        )
        self.db.set_connector_sync_state(
            tenant_id,
            status_indicator="GREEN",
            kb_status_message="Synchronized (Verified Baseline)",
            last_success_at=now,
            last_attempt_at=now,
            indexed_documents=len(upserts),
            last_added=len(upserts),
            last_updated=0,
            last_deleted=0,
            failed_attempts=0,
            last_error="",
        )

    # ---------------------------------------------- connector data extraction
    def _extract_from_connector(
        self, tenant: dict[str, Any], connector: dict[str, Any]
    ) -> tuple[list[tuple[Document, bool]], bool]:
        """Return ``(records, is_full_snapshot)`` from the configured connector."""
        ctype = connector.get("connector_type") or "scheduled_export"
        data_dir = Path(tenant["data_dir"])

        if ctype in {"scheduled_export", "admin_upload"}:
            export_dir = Path(connector["export_path"]) if connector.get("export_path") else data_dir
            if not export_dir.exists():
                raise FileNotFoundError(f"Configured export directory does not exist: {export_dir}")
            docs = load_documents(export_dir, include_structured=True)
            return [(d, False) for d in docs], True

        if ctype == "authorized_api":
            endpoint = (connector.get("endpoint_url") or "").strip()
            if not endpoint.startswith(("https://", "http://")):
                raise ValueError("Authorized ERP API connector requires a valid HTTP/HTTPS endpoint_url")
            headers = {"Accept": "application/json", "User-Agent": "CampusAI-ERP-Sync/1.0"}
            auth_env = (connector.get("auth_env_var") or "").strip()
            if auth_env:
                token = os.environ.get(auth_env, "")
                if not token:
                    raise PermissionError(f"Missing ERP API token in environment variable '{auth_env}'")
                headers["Authorization"] = f"Bearer {token}"
            req = urllib.request.Request(endpoint, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read()
            return extract_records_from_bytes("api_response.json", raw, origin_prefix="erp_api"), False

        if ctype == "authorized_db":
            dsn_env = (connector.get("db_dsn_env_var") or "").strip()
            query = (connector.get("db_query") or "").strip()
            if not dsn_env or not os.environ.get(dsn_env):
                raise PermissionError(f"Database connection path/DSN env var '{dsn_env or 'DB_DSN'}' is not set")
            if not query.lower().startswith("select ") or ";" in query.rstrip(";"):
                raise ValueError("Authorized DB sync only permits a single read-only SELECT statement")
            db_file = os.environ[dsn_env]
            conn = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True, timeout=10)
            conn.row_factory = sqlite3.Row
            try:
                rows = [dict(r) for r in conn.execute(query).fetchall()]
            finally:
                conn.close()
            if not rows:
                raise ValueError("Authorized DB query returned 0 rows")
            out: list[tuple[Document, bool]] = []
            for i, r in enumerate(rows, start=1):
                doc, is_del = normalize_record_to_document(r, default_prefix="erp_db", idx=i)
                if doc:
                    out.append((doc, is_del))
            return out, False

        raise ValueError(f"Unsupported connector_type '{ctype}'")

    # ---------------------------------------------- core 8-stage sync runner
    def run_sync(
        self,
        *,
        tenant_id: str,
        assistant: CampusAssistant,
        trigger_type: str = "manual",
        uploaded_records: list[tuple[Document, bool]] | None = None,
        snapshot_mode: bool = False,
        rebuild: bool = False,
        actor_id: str = "system",
        actor_role: str = "system",
    ) -> dict[str, Any]:
        tenant = self.db.get_tenant(tenant_id)
        if not tenant:
            raise ValueError(f"Unknown tenant '{tenant_id}'")

        connector = self.db.get_connector(tenant_id) or {}
        ctype = "admin_upload" if uploaded_records is not None else (connector.get("connector_type") or "scheduled_export")
        if trigger_type == "webhook":
            ctype = "webhook"
        elif rebuild:
            ctype = "full_rebuild"

        run_id = self.db.start_sync_run(tenant_id, trigger_type, ctype)
        now_attempt = utc_iso()

        # Mark YELLOW (Synchronization in progress)
        self.db.set_connector_sync_state(
            tenant_id,
            status_indicator="YELLOW",
            kb_status_message="Synchronization in progress...",
            last_attempt_at=now_attempt,
        )

        try:
            # Stage 2 & 3: Connector + Extraction
            if uploaded_records is not None:
                incoming = uploaded_records
                is_snapshot = snapshot_mode
            elif rebuild:
                docs_map = {d.id: d for d in load_documents(Path(tenant["data_dir"]), include_structured=True)}
                overlay_file = Path(tenant["index_dir"]) / "synced_erp_updates.json"
                if overlay_file.exists():
                    for d, is_del in extract_records_from_bytes("synced_erp_updates.json", overlay_file.read_bytes(), origin_prefix="overlay"):
                        if is_del:
                            docs_map.pop(d.id, None)
                        else:
                            docs_map[d.id] = d
                incoming = [(d, False) for d in docs_map.values()]
                is_snapshot = True
            else:
                incoming, is_snapshot = self._extract_from_connector(tenant, connector)

            # Stage 4 & 5: Change Detection + Cleaning
            ledger = self.db.get_kb_ledger(tenant_id)
            seen_ids: set[str] = set()
            added_docs: list[Document] = []
            updated_docs: list[Document] = []
            deleted_ids: list[str] = []
            unchanged_count = 0
            ledger_upserts: list[dict[str, Any]] = []

            for raw_doc, explicit_delete in incoming:
                cleaned_body = clean_text(raw_doc.text)
                doc = Document(
                    id=raw_doc.id.strip(),
                    text=cleaned_body,
                    category=clean_text(raw_doc.category).lower() or "general",
                    source_id=raw_doc.source_id or "ERP-SYNC",
                    confidence=raw_doc.confidence or "high",
                    metadata=raw_doc.metadata,
                )
                seen_ids.add(doc.id)
                prev = ledger.get(doc.id)

                if explicit_delete:
                    if prev and not prev["is_deleted"]:
                        deleted_ids.append(doc.id)
                    continue

                chash = _doc_hash(doc)
                if prev is None or prev["is_deleted"]:
                    added_docs.append(doc)
                    ledger_upserts.append(
                        {
                            "doc_id": doc.id,
                            "category": doc.category,
                            "text": doc.text,
                            "content_hash": chash,
                            "source_id": doc.source_id,
                            "confidence": doc.confidence,
                            "origin": trigger_type,
                        }
                    )
                elif prev["content_hash"] != chash:
                    updated_docs.append(doc)
                    ledger_upserts.append(
                        {
                            "doc_id": doc.id,
                            "category": doc.category,
                            "text": doc.text,
                            "content_hash": chash,
                            "source_id": doc.source_id,
                            "confidence": doc.confidence,
                            "origin": trigger_type,
                        }
                    )
                else:
                    unchanged_count += 1

            if is_snapshot:
                for doc_id, prev in ledger.items():
                    if not prev["is_deleted"] and doc_id not in seen_ids:
                        # Only auto-prune non-upload records when syncing scheduled export, or all on rebuild
                        if rebuild or prev.get("origin") in {"initial_seed", "scheduled", "manual", "bootstrap"}:
                            deleted_ids.append(doc_id)

            # Persist uploaded / webhook changes in the mutable tenant index dir (keeps git data_dir pristine)
            if uploaded_records is not None:
                self._persist_overlay_file(Path(tenant["index_dir"]), added_docs + updated_docs, deleted_ids)

            # Stage 6 & 7: Embedding Generation & Vector Database Update
            index_dir = Path(tenant["index_dir"])
            data_dir = Path(tenant["data_dir"])
            changed_docs = added_docs + updated_docs

            if rebuild:
                self.db.apply_kb_ledger_changes(tenant_id, ledger_upserts, deleted_ids)
                active_rows = self.db.list_active_kb_documents(tenant_id)
                full_docs = [
                    Document(
                        id=r["doc_id"],
                        text=r["text"],
                        category=r["category"],
                        source_id=r["source_id"],
                        confidence=r["confidence"],
                    )
                    for r in active_rows
                ]
                if not full_docs:
                    raise ValueError("Cannot rebuild an empty knowledge base")
                s = assistant.settings
                new_embedder = make_embedder(
                    s.embeddings_provider,
                    model_id=s.bedrock_embed_model_id,
                    region=s.bedrock_region,
                )
                new_store = VectorStore.build(full_docs, new_embedder)
                new_clf = IntentClassifier.train_from_csv(data_dir)
                fp = data_fingerprint(data_dir)
                new_store.save(index_dir, fp)
                new_clf.save(index_dir / "intent.pkl")
                # Stage 8: Atomic swap into active assistant
                assistant.store = new_store
                assistant.classifier = new_clf
                assistant.sources = load_sources(data_dir)
            else:
                if changed_docs or deleted_ids:
                    # Incremental delta: ONLY added + updated docs are embedded!
                    assistant.store.apply_delta(upserts=changed_docs, delete_ids=deleted_ids)
                    self.db.apply_kb_ledger_changes(tenant_id, ledger_upserts, deleted_ids)
                    fp = data_fingerprint(data_dir)
                    assistant.store.save(index_dir, fp)
                    assistant.sources = load_sources(data_dir)

            total_indexed = len(assistant.store.documents)
            now_done = utc_iso()
            interval = connector.get("schedule_interval") or "6h"
            sec = SCHEDULE_SECONDS.get(interval, 0)
            next_ep = (time.time() + sec) if sec > 0 else None
            next_iso = utc_iso(next_ep) if next_ep else None

            summary_msg = (
                f"Synchronized ({total_indexed} docs; +{len(added_docs)} new, "
                f"~{len(updated_docs)} updated, -{len(deleted_ids)} removed)"
            )
            self.db.finish_sync_run(
                run_id,
                status="success",
                total_indexed=total_indexed,
                added=len(added_docs),
                updated=len(updated_docs),
                deleted=len(deleted_ids),
                unchanged=unchanged_count,
            )
            self.db.set_connector_sync_state(
                tenant_id,
                status_indicator="GREEN",
                kb_status_message=summary_msg,
                last_success_at=now_done,
                next_run_epoch=next_ep,
                next_run_at=next_iso,
                indexed_documents=total_indexed,
                last_added=len(added_docs),
                last_updated=len(updated_docs),
                last_deleted=len(deleted_ids),
                last_error="",
            )
            self.db.log_event(
                "erp_sync_success",
                f"[{trigger_type}] {summary_msg}",
                tenant_id=tenant_id,
                actor_id=actor_id,
                actor_role=actor_role,
                level="info",
            )
            return {
                "run_id": run_id,
                "tenant_id": tenant_id,
                "status": "success",
                "status_indicator": "GREEN",
                "trigger_type": trigger_type,
                "connector_type": ctype,
                "total_indexed": total_indexed,
                "added": len(added_docs),
                "updated": len(updated_docs),
                "deleted": len(deleted_ids),
                "unchanged": unchanged_count,
                "reindexed_only_changed": not rebuild,
                "timestamp": now_done,
                "pipeline_stages": [
                    "ERP SYSTEM",
                    "DATA CONNECTOR",
                    "DATA EXTRACTION",
                    "CHANGE DETECTION",
                    "DATA CLEANING",
                    "EMBEDDING GENERATION",
                    "VECTOR DATABASE UPDATE",
                    "UPDATED AI KNOWLEDGE BASE",
                ],
            }

        except Exception as exc:
            # Retain the last successfully synchronized dataset in memory & on disk!
            err_text = f"{type(exc).__name__}: {exc}"
            prev_conn = self.db.get_connector(tenant_id) or {}
            last_ok = prev_conn.get("last_success_at") or "initial baseline"
            fails = int(prev_conn.get("failed_attempts") or 0) + 1
            warn = (
                f"Synchronization failed ({err_text}). Retaining last verified knowledge base "
                f"from {last_ok} ({len(assistant.store.documents)} documents active)."
            )

            interval = prev_conn.get("schedule_interval") or "6h"
            sec = SCHEDULE_SECONDS.get(interval, 0)
            next_ep = (time.time() + sec) if sec > 0 else None
            next_iso = utc_iso(next_ep) if next_ep else None

            self.db.finish_sync_run(
                run_id,
                status="failed",
                total_indexed=len(assistant.store.documents),
                warning_message=warn,
                error_message=err_text,
            )
            self.db.set_connector_sync_state(
                tenant_id,
                status_indicator="RED",
                kb_status_message=warn,
                next_run_epoch=next_ep,
                next_run_at=next_iso,
                indexed_documents=len(assistant.store.documents),
                failed_attempts=fails,
                last_error=err_text,
            )
            self.db.log_event(
                "erp_sync_failed",
                warn,
                tenant_id=tenant_id,
                actor_id=actor_id,
                actor_role=actor_role,
                level="error",
            )
            return {
                "run_id": run_id,
                "tenant_id": tenant_id,
                "status": "failed",
                "status_indicator": "RED",
                "warning": warn,
                "error": err_text,
                "retained_documents": len(assistant.store.documents),
                "last_successful_sync": last_ok,
            }

    @staticmethod
    def _persist_overlay_file(data_dir: Path, upserts: list[Document], deleted_ids: list[str]) -> None:
        data_dir.mkdir(parents=True, exist_ok=True)
        overlay_path = data_dir / "synced_erp_updates.json"
        existing: dict[str, dict] = {}
        if overlay_path.exists():
            try:
                raw = json.loads(overlay_path.read_text(encoding="utf-8"))
                for item in raw.get("records", []):
                    if item.get("doc_id"):
                        existing[item["doc_id"]] = item
            except Exception:
                existing = {}
        for d in upserts:
            existing[d.id] = {
                "doc_id": d.id,
                "category": d.category,
                "text": d.text,
                "source_id": d.source_id,
                "confidence": d.confidence,
            }
        for did in deleted_ids:
            existing.pop(did, None)
        overlay_path.write_text(json.dumps({"records": list(existing.values())}, indent=2, ensure_ascii=False), encoding="utf-8")
