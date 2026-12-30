"""Multi-tenant SQLite store, RBAC, SSO verification, and audit logging.

Security guarantees:
* Every institutional record (users, sessions, KB documents, sync history,
  chat history, ERP connectors) is keyed and filtered by ``tenant_id``.
* External university ERP passwords and CAPTCHA responses are NEVER stored.
* Platform admin / authorized institutional directory accounts use salted
  PBKDF2-HMAC-SHA256 hashes, with initial credentials configurable via
  environment variables (never hardcoded secrets in production).
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any


def utc_iso(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts if ts is not None else time.time()))


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120_000)
    return f"pbkdf2_sha256$120000${salt.hex()}${dk.hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, iters_s, salt_hex, hash_hex = encoded.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters_s))
        return hmac.compare_digest(dk.hex(), hash_hex)
    except Exception:
        return False


def create_sso_assertion(payload: dict[str, Any], secret: str) -> str:
    """Create an HMAC-SHA256 signed SSO assertion for authorized IdP callbacks."""
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
    sig = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def verify_sso_assertion(token: str, secret: str) -> dict[str, Any]:
    if not secret:
        raise ValueError("SSO secret is not configured")
    try:
        body, sig = token.rsplit(".", 1)
    except ValueError as exc:
        raise ValueError("Malformed SSO token") from exc
    expected = hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise ValueError("Invalid SSO token signature")
    payload = json.loads(base64.urlsafe_b64decode(body.encode("ascii")).decode("utf-8"))
    exp = payload.get("exp")
    if exp is not None and float(exp) < time.time():
        raise ValueError("SSO token has expired")
    return payload


SCHEDULE_SECONDS: dict[str, int] = {
    "manual": 0,
    "15m": 15 * 60,
    "30m": 30 * 60,
    "1h": 60 * 60,
    "6h": 6 * 60 * 60,
    "24h": 24 * 60 * 60,
    "daily": 24 * 60 * 60,
}


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS tenants (
    tenant_id       TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    short_name      TEXT NOT NULL,
    institution_type TEXT NOT NULL DEFAULT 'University',
    location        TEXT NOT NULL,
    city            TEXT NOT NULL DEFAULT '',
    state           TEXT NOT NULL DEFAULT '',
    country         TEXT NOT NULL DEFAULT 'India',
    website         TEXT NOT NULL DEFAULT '',
    logo_text       TEXT NOT NULL DEFAULT 'UNI',
    theme_primary   TEXT NOT NULL DEFAULT '#0e76bc',
    theme_secondary TEXT NOT NULL DEFAULT '#c8102e',
    erp_available   INTEGER NOT NULL DEFAULT 1,
    erp_name        TEXT NOT NULL DEFAULT '',
    erp_url         TEXT NOT NULL DEFAULT '',
    forgot_pwd_url  TEXT NOT NULL DEFAULT '',
    parent_reg_url  TEXT NOT NULL DEFAULT '',
    mfa_reg_url     TEXT NOT NULL DEFAULT '',
    auth_mode       TEXT NOT NULL DEFAULT 'authorized_directory_or_erp_redirect',
    status          TEXT NOT NULL DEFAULT 'active',
    data_dir        TEXT NOT NULL,
    index_dir       TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id       TEXT NOT NULL,
    external_id     TEXT NOT NULL,
    role            TEXT NOT NULL,
    full_name       TEXT NOT NULL,
    email           TEXT NOT NULL DEFAULT '',
    department      TEXT NOT NULL DEFAULT '',
    academic_year   TEXT NOT NULL DEFAULT '',
    section         TEXT NOT NULL DEFAULT '',
    password_hash   TEXT NOT NULL DEFAULT '',
    active          INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL,
    UNIQUE(tenant_id, external_id)
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash      TEXT PRIMARY KEY,
    user_id         INTEGER NOT NULL,
    tenant_id       TEXT NOT NULL,
    external_id     TEXT NOT NULL,
    role            TEXT NOT NULL,
    auth_method     TEXT NOT NULL,
    profile_json    TEXT NOT NULL DEFAULT '{}',
    expires_at      REAL NOT NULL,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS erp_connectors (
    tenant_id           TEXT PRIMARY KEY,
    connector_type      TEXT NOT NULL DEFAULT 'admin_upload',
    erp_name            TEXT NOT NULL DEFAULT '',
    endpoint_url        TEXT NOT NULL DEFAULT '',
    auth_env_var        TEXT NOT NULL DEFAULT '',
    export_path         TEXT NOT NULL DEFAULT '',
    db_dsn_env_var      TEXT NOT NULL DEFAULT '',
    db_query            TEXT NOT NULL DEFAULT '',
    schedule_interval   TEXT NOT NULL DEFAULT '6h',
    webhook_enabled     INTEGER NOT NULL DEFAULT 1,
    webhook_secret_env  TEXT NOT NULL DEFAULT 'CAMPUS_AI_WEBHOOK_SECRET',
    status_indicator    TEXT NOT NULL DEFAULT 'GREEN',
    kb_status_message   TEXT NOT NULL DEFAULT 'Initialized from verified dataset',
    last_success_at     TEXT DEFAULT NULL,
    last_attempt_at     TEXT DEFAULT NULL,
    next_run_epoch      REAL DEFAULT NULL,
    next_run_at         TEXT DEFAULT NULL,
    indexed_documents   INTEGER NOT NULL DEFAULT 0,
    last_added          INTEGER NOT NULL DEFAULT 0,
    last_updated        INTEGER NOT NULL DEFAULT 0,
    last_deleted        INTEGER NOT NULL DEFAULT 0,
    failed_attempts     INTEGER NOT NULL DEFAULT 0,
    last_error          TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (tenant_id) REFERENCES tenants(tenant_id)
);

CREATE TABLE IF NOT EXISTS kb_documents (
    tenant_id       TEXT NOT NULL,
    doc_id          TEXT NOT NULL,
    category        TEXT NOT NULL,
    text            TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    source_id       TEXT NOT NULL DEFAULT '-',
    confidence      TEXT NOT NULL DEFAULT 'high',
    origin          TEXT NOT NULL DEFAULT 'seed',
    is_deleted      INTEGER NOT NULL DEFAULT 0,
    updated_at      TEXT NOT NULL,
    PRIMARY KEY (tenant_id, doc_id)
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id       TEXT NOT NULL,
    trigger_type    TEXT NOT NULL,
    connector_type  TEXT NOT NULL,
    started_at      TEXT NOT NULL,
    finished_at     TEXT DEFAULT NULL,
    status          TEXT NOT NULL,
    total_indexed   INTEGER NOT NULL DEFAULT 0,
    added_count     INTEGER NOT NULL DEFAULT 0,
    updated_count   INTEGER NOT NULL DEFAULT 0,
    deleted_count   INTEGER NOT NULL DEFAULT 0,
    unchanged_count INTEGER NOT NULL DEFAULT 0,
    warning_message TEXT NOT NULL DEFAULT '',
    error_message   TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS institution_requests (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    reference_code      TEXT NOT NULL UNIQUE,
    institution_name    TEXT NOT NULL,
    institution_type    TEXT NOT NULL,
    official_email      TEXT NOT NULL,
    contact_person      TEXT NOT NULL,
    phone_number        TEXT NOT NULL,
    website             TEXT NOT NULL,
    country             TEXT NOT NULL,
    state               TEXT NOT NULL,
    city                TEXT NOT NULL,
    has_erp             INTEGER NOT NULL,
    erp_name            TEXT NOT NULL DEFAULT '',
    erp_provider        TEXT NOT NULL DEFAULT '',
    erp_website         TEXT NOT NULL DEFAULT '',
    api_availability    TEXT NOT NULL DEFAULT '',
    integration_docs    TEXT NOT NULL DEFAULT '',
    export_formats      TEXT NOT NULL DEFAULT '',
    requirements_notes  TEXT NOT NULL DEFAULT '',
    status              TEXT NOT NULL DEFAULT 'pending',
    review_notes        TEXT NOT NULL DEFAULT '',
    reviewed_by         TEXT NOT NULL DEFAULT '',
    reviewed_at         TEXT DEFAULT NULL,
    provisioned_tenant  TEXT DEFAULT NULL,
    created_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_history (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id       TEXT NOT NULL,
    user_external_id TEXT NOT NULL,
    role            TEXT NOT NULL,
    content         TEXT NOT NULL,
    intent          TEXT NOT NULL DEFAULT '',
    grounded        INTEGER NOT NULL DEFAULT 1,
    latency_ms      REAL NOT NULL DEFAULT 0,
    sources_json    TEXT NOT NULL DEFAULT '[]',
    erp_links_json  TEXT NOT NULL DEFAULT '[]',
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id       TEXT NOT NULL DEFAULT 'platform',
    actor_id        TEXT NOT NULL DEFAULT 'system',
    actor_role      TEXT NOT NULL DEFAULT 'system',
    level           TEXT NOT NULL DEFAULT 'info',
    action          TEXT NOT NULL,
    detail          TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL
);
"""


class PlatformDB:
    """Thread-safe multi-tenant database layer."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        # Ephemeral in-memory human verification challenges: id -> (hash, expires_at)
        # Never written to the database; responses are never stored.
        self._challenges: dict[str, tuple[str, float]] = {}
        self._consumed_challenges: dict[str, float] = {}
        self._challenge_secret = default_credential(
            "CAMPUS_AI_SSO_SECRET", "campus-ai-local-sso-dev-secret-change-me"
        ).encode("utf-8")
        self._init_schema()

    @contextlib.contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA_SQL)

    # ------------------------------------------------- ephemeral verification
    def create_verification_challenge(self) -> dict[str, str]:
        now = time.time()
        # Purge expired challenges
        for cid in [c for c, (_, exp) in self._challenges.items() if exp < now]:
            self._challenges.pop(cid, None)
        for cid in [c for c, exp in self._consumed_challenges.items() if exp < now]:
            self._consumed_challenges.pop(cid, None)

        alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
        code = "".join(secrets.choice(alphabet) for _ in range(6))
        nonce = secrets.token_hex(6)
        exp_int = int(now + 300)
        sig = hmac.new(
            self._challenge_secret,
            f"{nonce}:{exp_int}:{code.lower()}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:32]
        cid = f"{nonce}.{exp_int}.{sig}"
        self._challenges[cid] = (sha256_hex(code.lower()), float(exp_int))
        return {"challenge_id": cid, "display_code": code}

    def verify_and_consume_challenge(self, challenge_id: str, user_input: str) -> bool:
        cid = (challenge_id or "").strip()
        clean_input = (user_input or "").strip().lower()
        if not cid or not clean_input:
            return False
        now = time.time()
        if cid in self._consumed_challenges:
            return False

        entry = self._challenges.pop(cid, None)
        if entry is not None:
            expected_hash, exp = entry
            self._consumed_challenges[cid] = exp
            if now > exp:
                return False
            return hmac.compare_digest(expected_hash, sha256_hex(clean_input))

        # Stateless HMAC fallback for multi-instance serverless deployments (e.g., Vercel)
        parts = cid.split(".")
        if len(parts) != 3:
            return False
        nonce, exp_str, sig = parts
        try:
            exp_int = int(exp_str)
        except ValueError:
            return False
        if now > exp_int:
            return False
        expected_sig = hmac.new(
            self._challenge_secret,
            f"{nonce}:{exp_int}:{clean_input}".encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:32]
        if hmac.compare_digest(sig, expected_sig):
            self._consumed_challenges[cid] = float(exp_int)
            return True
        return False

    # ------------------------------------------------------------ audit logs
    def log_event(
        self,
        action: str,
        detail: str = "",
        *,
        tenant_id: str = "platform",
        actor_id: str = "system",
        actor_role: str = "system",
        level: str = "info",
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO audit_logs (tenant_id, actor_id, actor_role, level, action, detail, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (tenant_id, actor_id, actor_role, level, action, detail[:1000], utc_iso()),
            )

    def list_audit_logs(self, tenant_id: str | None = None, level: str | None = None, limit: int = 100) -> list[dict]:
        clauses, params = [], []
        if tenant_id:
            clauses.append("tenant_id = ?")
            params.append(tenant_id)
        if level:
            clauses.append("level = ?")
            params.append(level)
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM audit_logs {where} ORDER BY id DESC LIMIT ?",
                (*params, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    # --------------------------------------------------------------- tenants
    def upsert_tenant(self, data: dict[str, Any]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tenants (
                    tenant_id, name, short_name, institution_type, location, city, state, country,
                    website, logo_text, theme_primary, theme_secondary, erp_available, erp_name,
                    erp_url, forgot_pwd_url, parent_reg_url, mfa_reg_url, auth_mode, status,
                    data_dir, index_dir, created_at
                ) VALUES (
                    :tenant_id, :name, :short_name, :institution_type, :location, :city, :state, :country,
                    :website, :logo_text, :theme_primary, :theme_secondary, :erp_available, :erp_name,
                    :erp_url, :forgot_pwd_url, :parent_reg_url, :mfa_reg_url, :auth_mode, :status,
                    :data_dir, :index_dir, :created_at
                )
                ON CONFLICT(tenant_id) DO UPDATE SET
                    name=excluded.name,
                    short_name=excluded.short_name,
                    location=excluded.location,
                    website=excluded.website,
                    erp_available=excluded.erp_available,
                    erp_name=excluded.erp_name,
                    erp_url=excluded.erp_url
                """,
                data,
            )

    def get_tenant(self, tenant_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM tenants WHERE tenant_id = ?", (tenant_id,)).fetchone()
            return dict(row) if row else None

    def list_tenants(self, active_only: bool = False) -> list[dict[str, Any]]:
        sql = "SELECT * FROM tenants" + (" WHERE status = 'active'" if active_only else "") + " ORDER BY created_at ASC"
        with self._lock, self._connect() as conn:
            return [dict(r) for r in conn.execute(sql).fetchall()]

    def set_tenant_status(self, tenant_id: str, status: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("UPDATE tenants SET status = ? WHERE tenant_id = ?", (status, tenant_id))
            return cur.rowcount > 0

    # ------------------------------------------------------- users & sessions
    def upsert_user(self, user: dict[str, Any]) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO users (
                    tenant_id, external_id, role, full_name, email, department,
                    academic_year, section, password_hash, active, created_at
                ) VALUES (
                    :tenant_id, :external_id, :role, :full_name, :email, :department,
                    :academic_year, :section, :password_hash, :active, :created_at
                )
                ON CONFLICT(tenant_id, external_id) DO UPDATE SET
                    full_name=excluded.full_name,
                    department=excluded.department,
                    academic_year=excluded.academic_year,
                    section=excluded.section,
                    role=excluded.role
                """,
                user,
            )

    def get_user(self, tenant_id: str, external_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM users WHERE tenant_id = ? AND LOWER(external_id) = LOWER(?) AND active = 1",
                (tenant_id, external_id.strip()),
            ).fetchone()
            return dict(row) if row else None

    def list_tenant_users(self, tenant_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, tenant_id, external_id, role, full_name, email, department, academic_year, section, active, created_at "
                "FROM users WHERE tenant_id = ? ORDER BY role, external_id",
                (tenant_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def create_session(
        self,
        *,
        user_id: int,
        tenant_id: str,
        external_id: str,
        role: str,
        auth_method: str,
        profile: dict[str, Any],
        ttl_seconds: int = 8 * 3600,
    ) -> str:
        raw_token = secrets.token_urlsafe(32)
        thash = sha256_hex(raw_token)
        exp = time.time() + ttl_seconds
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions (token_hash, user_id, tenant_id, external_id, role, auth_method, profile_json, expires_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (thash, user_id, tenant_id, external_id, role, auth_method, json.dumps(profile), exp, utc_iso()),
            )
        return raw_token

    def get_session(self, raw_token: str) -> dict[str, Any] | None:
        if not raw_token:
            return None
        thash = sha256_hex(raw_token)
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM sessions WHERE token_hash = ?", (thash,)).fetchone()
            if not row:
                return None
            if float(row["expires_at"]) < time.time():
                conn.execute("DELETE FROM sessions WHERE token_hash = ?", (thash,))
                return None
            out = dict(row)
            out["profile"] = json.loads(out.pop("profile_json") or "{}")
            return out

    def delete_session(self, raw_token: str) -> None:
        if not raw_token:
            return
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (sha256_hex(raw_token),))

    # -------------------------------------------------------- ERP connectors
    def ensure_connector(self, tenant_id: str, erp_name: str, schedule_interval: str = "6h") -> None:
        sec = SCHEDULE_SECONDS.get(schedule_interval, 6 * 3600)
        next_ep = (time.time() + sec) if sec > 0 else None
        next_iso = utc_iso(next_ep) if next_ep else None
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO erp_connectors (
                    tenant_id, connector_type, erp_name, schedule_interval,
                    status_indicator, kb_status_message, next_run_epoch, next_run_at
                ) VALUES (?, 'scheduled_export', ?, ?, 'GREEN', 'Active & verified', ?, ?)
                ON CONFLICT(tenant_id) DO NOTHING
                """,
                (tenant_id, erp_name, schedule_interval, next_ep, next_iso),
            )

    def get_connector(self, tenant_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM erp_connectors WHERE tenant_id = ?", (tenant_id,)).fetchone()
            return dict(row) if row else None

    def update_connector_config(self, tenant_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        allowed = {
            "connector_type",
            "erp_name",
            "endpoint_url",
            "auth_env_var",
            "export_path",
            "db_dsn_env_var",
            "db_query",
            "schedule_interval",
            "webhook_enabled",
            "webhook_secret_env",
        }
        clean = {k: v for k, v in updates.items() if k in allowed}
        if "schedule_interval" in clean:
            interval = str(clean["schedule_interval"])
            if interval not in SCHEDULE_SECONDS:
                raise ValueError(f"Unsupported schedule '{interval}'")
            sec = SCHEDULE_SECONDS[interval]
            clean["next_run_epoch"] = (time.time() + sec) if sec > 0 else None
            clean["next_run_at"] = utc_iso(clean["next_run_epoch"]) if clean["next_run_epoch"] else None

        if clean:
            sets = ", ".join(f"{k} = ?" for k in clean)
            with self._lock, self._connect() as conn:
                conn.execute(f"UPDATE erp_connectors SET {sets} WHERE tenant_id = ?", (*clean.values(), tenant_id))
        return self.get_connector(tenant_id) or {}

    def set_connector_sync_state(self, tenant_id: str, **fields: Any) -> None:
        if not fields:
            return
        sets = ", ".join(f"{k} = ?" for k in fields)
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE erp_connectors SET {sets} WHERE tenant_id = ?", (*fields.values(), tenant_id))

    def due_scheduled_tenants(self) -> list[str]:
        now = time.time()
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT c.tenant_id FROM erp_connectors c
                JOIN tenants t ON t.tenant_id = c.tenant_id
                WHERE t.status = 'active'
                  AND c.schedule_interval != 'manual'
                  AND c.next_run_epoch IS NOT NULL
                  AND c.next_run_epoch <= ?
                  AND c.status_indicator != 'YELLOW'
                """,
                (now,),
            ).fetchall()
            return [str(r["tenant_id"]) for r in rows]

    # ---------------------------------------------------- KB document ledger
    def get_kb_ledger(self, tenant_id: str) -> dict[str, dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT doc_id, category, text, content_hash, source_id, confidence, origin, is_deleted "
                "FROM kb_documents WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchall()
            return {str(r["doc_id"]): dict(r) for r in rows}

    def apply_kb_ledger_changes(
        self,
        tenant_id: str,
        upserts: list[dict[str, Any]],
        deleted_ids: list[str],
        *,
        replace_all: bool = False,
    ) -> None:
        now = utc_iso()
        with self._lock, self._connect() as conn:
            if replace_all:
                conn.execute("DELETE FROM kb_documents WHERE tenant_id = ?", (tenant_id,))
            if upserts:
                conn.executemany(
                    """
                    INSERT INTO kb_documents (
                        tenant_id, doc_id, category, text, content_hash, source_id, confidence, origin, is_deleted, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    ON CONFLICT(tenant_id, doc_id) DO UPDATE SET
                        category=excluded.category,
                        text=excluded.text,
                        content_hash=excluded.content_hash,
                        source_id=excluded.source_id,
                        confidence=excluded.confidence,
                        origin=excluded.origin,
                        is_deleted=0,
                        updated_at=excluded.updated_at
                    """,
                    [
                        (
                            tenant_id,
                            u["doc_id"],
                            u["category"],
                            u["text"],
                            u["content_hash"],
                            u.get("source_id", "-"),
                            u.get("confidence", "high"),
                            u.get("origin", "sync"),
                            now,
                        )
                        for u in upserts
                    ],
                )
            if deleted_ids:
                conn.executemany(
                    "UPDATE kb_documents SET is_deleted = 1, updated_at = ? WHERE tenant_id = ? AND doc_id = ?",
                    [(now, tenant_id, did) for did in deleted_ids],
                )

    def list_active_kb_documents(self, tenant_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT doc_id, category, text, source_id, confidence, origin, updated_at "
                "FROM kb_documents WHERE tenant_id = ? AND is_deleted = 0 ORDER BY doc_id",
                (tenant_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------- sync runs
    def start_sync_run(self, tenant_id: str, trigger_type: str, connector_type: str) -> int:
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO sync_runs (tenant_id, trigger_type, connector_type, started_at, status) "
                "VALUES (?, ?, ?, ?, 'running')",
                (tenant_id, trigger_type, connector_type, utc_iso()),
            )
            return int(cur.lastrowid)

    def finish_sync_run(
        self,
        run_id: int,
        *,
        status: str,
        total_indexed: int = 0,
        added: int = 0,
        updated: int = 0,
        deleted: int = 0,
        unchanged: int = 0,
        warning_message: str = "",
        error_message: str = "",
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE sync_runs SET
                    finished_at = ?, status = ?, total_indexed = ?,
                    added_count = ?, updated_count = ?, deleted_count = ?, unchanged_count = ?,
                    warning_message = ?, error_message = ?
                WHERE id = ?
                """,
                (
                    utc_iso(),
                    status,
                    total_indexed,
                    added,
                    updated,
                    deleted,
                    unchanged,
                    warning_message,
                    error_message,
                    run_id,
                ),
            )

    def list_sync_runs(self, tenant_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if tenant_id:
                rows = conn.execute(
                    "SELECT * FROM sync_runs WHERE tenant_id = ? ORDER BY id DESC LIMIT ?",
                    (tenant_id, limit),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
            return [dict(r) for r in rows]

    # ----------------------------------------------- institution requests
    def create_institution_request(self, req: dict[str, Any]) -> dict[str, Any]:
        ref = f"INST-{int(time.time()) % 100000:05d}-{secrets.token_hex(2).upper()}"
        now = utc_iso()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO institution_requests (
                    reference_code, institution_name, institution_type, official_email,
                    contact_person, phone_number, website, country, state, city,
                    has_erp, erp_name, erp_provider, erp_website, api_availability,
                    integration_docs, export_formats, requirements_notes, status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                """,
                (
                    ref,
                    req["institution_name"],
                    req["institution_type"],
                    req["official_email"],
                    req["contact_person"],
                    req["phone_number"],
                    req["website"],
                    req["country"],
                    req["state"],
                    req["city"],
                    1 if req.get("has_erp") else 0,
                    req.get("erp_name", ""),
                    req.get("erp_provider", ""),
                    req.get("erp_website", ""),
                    req.get("api_availability", ""),
                    req.get("integration_docs", ""),
                    req.get("export_formats", ""),
                    req.get("requirements_notes", ""),
                    now,
                ),
            )
            rid = int(cur.lastrowid)
            row = conn.execute("SELECT * FROM institution_requests WHERE id = ?", (rid,)).fetchone()
            return dict(row)

    def list_institution_requests(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM institution_requests WHERE status = ? ORDER BY id DESC", (status,)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM institution_requests ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def get_institution_request(self, req_id: int) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM institution_requests WHERE id = ?", (req_id,)).fetchone()
            return dict(row) if row else None

    def mark_institution_request(
        self, req_id: int, *, status: str, reviewed_by: str, review_notes: str = "", provisioned_tenant: str | None = None
    ) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE institution_requests SET
                    status = ?, reviewed_by = ?, review_notes = ?, reviewed_at = ?, provisioned_tenant = ?
                WHERE id = ?
                """,
                (status, reviewed_by, review_notes, utc_iso(), provisioned_tenant, req_id),
            )

    # --------------------------------------------- isolated chat & AI metrics
    def record_chat_exchange(
        self,
        *,
        tenant_id: str,
        user_external_id: str,
        question: str,
        response: dict[str, Any],
    ) -> None:
        now = utc_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO chat_history (tenant_id, user_external_id, role, content, created_at) VALUES (?, ?, 'user', ?, ?)",
                (tenant_id, user_external_id, question, now),
            )
            conn.execute(
                """
                INSERT INTO chat_history (
                    tenant_id, user_external_id, role, content, intent, grounded, latency_ms, sources_json, erp_links_json, created_at
                ) VALUES (?, ?, 'assistant', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tenant_id,
                    user_external_id,
                    response.get("answer", ""),
                    response.get("intent", ""),
                    1 if response.get("grounded") else 0,
                    float(response.get("latency_ms", 0.0)),
                    json.dumps(response.get("sources", [])),
                    json.dumps(response.get("erp_links", [])),
                    now,
                ),
            )

    def get_user_chat_history(self, tenant_id: str, user_external_id: str, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, intent, grounded, latency_ms, sources_json, erp_links_json, created_at "
                "FROM chat_history WHERE tenant_id = ? AND user_external_id = ? ORDER BY id DESC LIMIT ?",
                (tenant_id, user_external_id, limit),
            ).fetchall()
            out = []
            for r in reversed(rows):
                d = dict(r)
                d["sources"] = json.loads(d.pop("sources_json") or "[]")
                d["erp_links"] = json.loads(d.pop("erp_links_json") or "[]")
                out.append(d)
            return out

    def clear_user_chat_history(self, tenant_id: str, user_external_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "DELETE FROM chat_history WHERE tenant_id = ? AND user_external_id = ?",
                (tenant_id, user_external_id),
            )

    def get_usage_metrics(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            per_tenant = conn.execute(
                """
                SELECT
                    t.tenant_id,
                    t.name,
                    t.status,
                    COALESCE(c.indexed_documents, 0) AS indexed_documents,
                    COALESCE(c.status_indicator, 'GREEN') AS sync_status,
                    COALESCE(c.failed_attempts, 0) AS failed_syncs,
                    COUNT(ch.id) AS total_queries,
                    SUM(CASE WHEN ch.grounded = 1 THEN 1 ELSE 0 END) AS grounded_queries,
                    ROUND(AVG(ch.latency_ms), 1) AS avg_latency_ms
                FROM tenants t
                LEFT JOIN erp_connectors c ON c.tenant_id = t.tenant_id
                LEFT JOIN chat_history ch ON ch.tenant_id = t.tenant_id AND ch.role = 'assistant'
                GROUP BY t.tenant_id
                ORDER BY t.created_at ASC
                """
            ).fetchall()
            pending_reqs = conn.execute(
                "SELECT COUNT(*) AS n FROM institution_requests WHERE status = 'pending'"
            ).fetchone()["n"]
            error_count = conn.execute(
                "SELECT COUNT(*) AS n FROM audit_logs WHERE level = 'error'"
            ).fetchone()["n"]
            items = [dict(r) for r in per_tenant]
            return {
                "tenants_total": len(items),
                "tenants_active": sum(1 for x in items if x["status"] == "active"),
                "pending_registrations": int(pending_reqs),
                "total_indexed_documents": sum(int(x["indexed_documents"] or 0) for x in items),
                "total_queries": sum(int(x["total_queries"] or 0) for x in items),
                "integration_errors": int(error_count),
                "by_tenant": items,
            }


def default_credential(env_name: str, fallback_dev_value: str) -> str:
    """Read initial password/secret from environment, with safe local-dev fallback."""
    return os.environ.get(env_name, fallback_dev_value)
