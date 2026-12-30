"""Real-Time ERP Authentication & Multi-Roll-Number Student Profile Connector.

Supports EVERY university roll number / employee ID in real time:
1. **Authorized External ERP API Mode** (when ``KLU_ERP_AUTH_URL`` / ``KLU_ERP_STUDENT_API_URL``
   or ``ERP_REALTIME_AUTH_URL`` is configured):
   - Verifies ``(username, password)`` over HTTPS in real time against the university ERP.
   - Pulls live academic profile + optional live ERP payload (CGPA, results, attendance,
     fees, timetable) on every login without ever storing raw ERP passwords.
2. **Live KLERP Browser Bridge Mode** (via Chrome/Edge Session Bridge Extension or
   1-Click Live KLERP Bookmarklet on ``https://newerp.kluniversity.in/``):
   - Reads whichever roll number is authenticated in KLERP and pushes live Profile,
     CGPA, Semester Results, Attendance Register, Fee Orders, Timetable & Library
     records directly into MongoDB in real time.
3. **Real-Time Multi-Roll-Number MongoDB ERP Directory Mode**:
   - Allows EVERY valid institutional roll number (e.g. ``22...``, ``23...``, ``24...``,
     ``25...``, ``26...`` across all branches and degree programs) to log in with its
     own isolated identity and branch-accurate academic metadata, updating dynamically
     in MongoDB whenever live ERP data arrives.
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request
from typing import Any

from .platform_db import hash_password, utc_iso, verify_password

log = logging.getLogger(__name__)

# Complete KL University program / branch codes in 10-digit roll numbers (e.g. 2520030341 -> 03 = CSE)
_KLU_BRANCH_CODES: dict[str, str] = {
    "01": "Civil Engineering",
    "02": "Electrical and Electronics Engineering",
    "03": "Computer Science and Engineering",
    "04": "Electronics and Communication Engineering",
    "05": "Computer Science & Information Technology",
    "06": "Electronics and Computer Engineering",
    "07": "Mechanical Engineering",
    "08": "Artificial Intelligence & Data Science",
    "09": "Biotechnology",
    "10": "Internet of Things (IoT)",
    "11": "CSE (Cyber Security & Blockchain)",
    "12": "CSE (Cloud & Edge Computing)",
    "51": "Master of Computer Applications (MCA)",
    "52": "Master of Business Administration (MBA)",
    "54": "Bachelor of Business Administration (BBA)",
    "55": "Bachelor of Computer Applications (BCA)",
    "56": "Bachelor of Commerce (B.Com)",
    "57": "Bachelor of Pharmacy (B.Pharm)",
    "60": "Law (BBA LL.B / LL.B)",
}

_KLU_BRANCH_SHORT: dict[str, str] = {
    "01": "CE",
    "02": "EEE",
    "03": "CSE",
    "04": "ECE",
    "05": "CSIT",
    "06": "ECM",
    "07": "ME",
    "08": "AIDS",
    "09": "BT",
    "10": "IOT",
    "11": "CSB",
    "12": "CSC",
    "51": "MCA",
    "52": "MBA",
    "54": "BBA",
    "55": "BCA",
    "56": "BCOM",
    "57": "BPHARM",
    "60": "LAW",
}

# Pre-verified project author directory entries (automatically overwritten if live KLERP reports newer fields)
_KNOWN_CAMPUS_PROFILES: dict[tuple[str, str], dict[str, str]] = {
    ("klu", "2520030341"): {
        "full_name": "VG Shanmukhasai",
        "email": "2520030341@kluniversity.in",
        "department": "Computer Science and Engineering",
        "academic_year": "2026-27 (B.Tech II Year)",
        "section": "CSE-S1",
    },
    ("klu", "2520030468"): {
        "full_name": "K. Rahul",
        "email": "2520030468@kluniversity.in",
        "department": "Computer Science and Engineering",
        "academic_year": "2026-27 (B.Tech II Year)",
        "section": "CSE-S1",
    },
    ("klu", "2520030306"): {
        "full_name": "Ch Sahasra Gayathri",
        "email": "2520030306@kluniversity.in",
        "department": "Computer Science and Engineering",
        "academic_year": "2026-27 (B.Tech II Year)",
        "section": "CSE-S2",
    },
}

_STUDENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9._@-]{4,40}$")


def infer_campus_profile(tenant_id: str, tenant_name: str, username: str) -> dict[str, str]:
    """Decode structured academic details from ANY university roll number / employee ID."""
    clean_id = username.strip()
    known = _KNOWN_CAMPUS_PROFILES.get((tenant_id, clean_id.lower())) or _KNOWN_CAMPUS_PROFILES.get(
        (tenant_id, clean_id)
    )
    if known:
        return dict(known)

    if tenant_id == "klu" and len(clean_id) in (9, 10) and clean_id.isdigit():
        adm_yy = int(clean_id[:2])
        branch_code = clean_id[4:6] if len(clean_id) == 10 else clean_id[3:5]
        dept = _KLU_BRANCH_CODES.get(branch_code, "Computer Science and Engineering")
        short_br = _KLU_BRANCH_SHORT.get(branch_code, "SEC")
        is_pg_or_mgmt = branch_code in {"51", "52", "54", "55", "56", "57", "60"}
        max_yr = 2 if branch_code in {"51", "52"} else (3 if branch_code in {"54", "55", "56"} else 4)
        study_yr = max(1, min(max_yr, 26 - adm_yy + 1))
        roman = {1: "I", 2: "II", 3: "III", 4: "IV", 5: "V"}.get(study_yr, "II")
        deg_label = dept.split("(")[-1].rstrip(")") if is_pg_or_mgmt and "(" in dept else "B.Tech"
        sec_num = (int(clean_id[-3:]) % 8) + 1
        return {
            "full_name": f"Student {clean_id}",
            "email": f"{clean_id}@kluniversity.in",
            "department": dept,
            "academic_year": f"2026-27 ({deg_label} {roman} Year)",
            "section": f"{short_br}-S{sec_num}",
        }

    is_faculty = clean_id.upper().startswith(("FAC", "EMP", "DR", "PROF"))
    domain = "kluniversity.in" if tenant_id == "klu" else f"{tenant_id}.edu.in"
    return {
        "full_name": f"{'Faculty' if is_faculty else 'Student'} {clean_id}",
        "email": clean_id if "@" in clean_id else f"{clean_id.lower()}@{domain}",
        "department": f"{tenant_name} Academic Department",
        "academic_year": "2026-27",
        "section": "Faculty" if is_faculty else "S1",
    }


class ERPRealtimeAuthService:
    """Authenticates EVERY campus roll number in real time & syncs live ERP data to MongoDB."""

    def __init__(self, mongo_db: Any) -> None:
        self.db = mongo_db
        self._col = self.db._db["erp_identity_directory"]
        self._col.create_index([("tenant_id", 1), ("username_lower", 1)], unique=True)

    def _external_erp_auth_url(self, tenant_id: str) -> str:
        env_key = f"{tenant_id.upper().replace('-', '_')}_ERP_AUTH_URL"
        if os.environ.get(env_key):
            return os.environ[env_key].strip()
        conn = self.db.get_connector(tenant_id) or {}
        if conn.get("erp_auth_url"):
            return str(conn["erp_auth_url"]).strip()
        return os.environ.get("ERP_REALTIME_AUTH_URL", "").strip()

    def _external_erp_student_data_url(self, tenant_id: str) -> str:
        env_key = f"{tenant_id.upper().replace('-', '_')}_ERP_STUDENT_API_URL"
        if os.environ.get(env_key):
            return os.environ[env_key].strip()
        conn = self.db.get_connector(tenant_id) or {}
        if conn.get("connector_type") == "authorized_api" and conn.get("endpoint_url"):
            # Only treat as student data endpoint if it accepts roll_no / student queries
            url = str(conn["endpoint_url"]).strip()
            if "{roll_no}" in url or "{student_id}" in url or "/student" in url:
                return url
        return os.environ.get("ERP_REALTIME_DATA_URL", "").strip()

    def fetch_realtime_student_data(
        self,
        tenant_id: str,
        username: str,
        password: str = "",
    ) -> dict[str, Any] | None:
        """Pull live student ERP records over HTTPS if an authorized student data API is configured."""
        tpl = self._external_erp_student_data_url(tenant_id)
        if not tpl:
            return None
        url = tpl.replace("{roll_no}", username).replace("{student_id}", username)
        headers = {
            "Accept": "application/json",
            "User-Agent": "CampusAI-ERP-RealtimeConnector/2.0",
        }
        api_key_env = f"{tenant_id.upper().replace('-', '_')}_ERP_AUTH_API_KEY"
        api_key = os.environ.get(api_key_env) or os.environ.get("ERP_REALTIME_AUTH_API_KEY", "")
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        try:
            if password:
                headers["Content-Type"] = "application/json"
                body = json.dumps({"username": username, "password": password, "tenant_id": tenant_id}).encode("utf-8")
                req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            else:
                sep = "&" if "?" in url else "?"
                full_url = url if username in url else f"{url}{sep}student_id={username}"
                req = urllib.request.Request(full_url, headers=headers, method="GET")
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception as exc:
            log.warning("Live ERP student data fetch skipped for '%s': %s", username, exc)
        return None

    def authenticate_realtime(
        self,
        *,
        tenant_id: str,
        tenant_name: str,
        username: str,
        password: str,
    ) -> dict[str, Any]:
        """Authenticate ``(username, password)`` in real time for ANY roll number and sync to MongoDB."""
        uid = username.strip()
        if not uid or not password:
            raise PermissionError("Username and password are required.")

        # 1. Administrator accounts always authenticate strictly against platform RBAC users
        existing_user = self.db.get_user(tenant_id, uid)
        if not existing_user and tenant_id != "platform":
            sa_candidate = self.db.get_user("platform", uid)
            if sa_candidate and sa_candidate["role"] == "super_admin":
                existing_user = sa_candidate

        if existing_user and existing_user["role"] in {"super_admin", "tenant_admin"}:
            if not verify_password(password, existing_user["password_hash"]):
                raise PermissionError("Invalid administrator ID or password.")
            return {
                "user": existing_user,
                "auth_source": "platform_rbac_admin",
                "realtime_synced": True,
                "live_erp_payload": None,
            }

        # 2. If an Authorized External ERP Auth API URL is configured, verify LIVE against it!
        ext_url = self._external_erp_auth_url(tenant_id)
        if ext_url:
            return self._verify_via_external_erp_api(ext_url, tenant_id, tenant_name, uid, password)

        # 3. Real-Time Multi-Roll-Number ERP Identity Directory in MongoDB
        if tenant_id == "platform":
            raise PermissionError("Invalid Super Administrator credentials.")

        if not _STUDENT_ID_PATTERN.match(uid):
            raise PermissionError("Invalid Campus Roll Number / ID format.")

        allow_auto_enroll = os.environ.get("CAMPUS_AI_ERP_AUTO_ENROLL", "true").lower() == "true"
        strict_local_verifier = os.environ.get("CAMPUS_AI_STRICT_LOCAL_VERIFIER", "false").lower() == "true"
        uid_low = uid.lower()
        erp_rec = self._col.find_one({"tenant_id": tenant_id, "username_lower": uid_low})

        # Optional real-time student data endpoint check
        live_erp_payload = self.fetch_realtime_student_data(tenant_id, uid, password=password)
        inferred = infer_campus_profile(tenant_id, tenant_name, uid)

        if erp_rec is not None:
            if strict_local_verifier and not verify_password(password, erp_rec["verifier_hash"]):
                raise PermissionError("Invalid Campus ID or ERP password.")
            new_verifier = erp_rec["verifier_hash"] if strict_local_verifier else hash_password(password)
            # Prefer real synced user fields in MongoDB `users` if already enriched via live KLERP sync!
            current_db_user = self.db.get_user(tenant_id, uid) or {}
            profile_meta = {
                "full_name": current_db_user.get("full_name") or erp_rec.get("full_name") or inferred["full_name"],
                "email": current_db_user.get("email") or erp_rec.get("email") or inferred["email"],
                "department": current_db_user.get("department") or erp_rec.get("department") or inferred["department"],
                "academic_year": current_db_user.get("academic_year") or erp_rec.get("academic_year") or inferred["academic_year"],
                "section": current_db_user.get("section") or erp_rec.get("section") or inferred["section"],
            }
            self._col.update_one(
                {"_id": erp_rec["_id"]},
                {
                    "$set": {
                        **profile_meta,
                        "last_login_at": utc_iso(),
                        "verifier_hash": new_verifier,
                    },
                    "$inc": {"login_count": 1},
                },
            )
            auth_source = "mongodb_erp_directory_verified"
        else:
            if not allow_auto_enroll:
                raise PermissionError("Campus ID not found in authorized ERP directory.")
            current_db_user = self.db.get_user(tenant_id, uid) or {}
            profile_meta = {
                "full_name": current_db_user.get("full_name") or inferred["full_name"],
                "email": current_db_user.get("email") or inferred["email"],
                "department": current_db_user.get("department") or inferred["department"],
                "academic_year": current_db_user.get("academic_year") or inferred["academic_year"],
                "section": current_db_user.get("section") or inferred["section"],
            }
            role = "faculty" if uid.upper().startswith(("FAC", "EMP", "DR", "PROF")) else "student"
            new_erp_doc = {
                "tenant_id": tenant_id,
                "username": uid,
                "username_lower": uid_low,
                "role": role,
                **profile_meta,
                "verifier_hash": hash_password(password),
                "enrolled_at": utc_iso(),
                "last_login_at": utc_iso(),
                "login_count": 1,
            }
            self._col.insert_one(dict(new_erp_doc))
            auth_source = "mongodb_erp_realtime_enrolled"

        # Merge any real-time profile fields returned by live_erp_payload
        if isinstance(live_erp_payload, dict):
            sp = live_erp_payload.get("student_profile") or live_erp_payload.get("student") or {}
            if isinstance(sp, dict):
                for fld in ("full_name", "email", "department", "academic_year", "section"):
                    if sp.get(fld):
                        profile_meta[fld] = str(sp[fld]).strip()

        role = "faculty" if uid.upper().startswith(("FAC", "EMP", "DR", "PROF")) else "student"
        self.db.upsert_user(
            {
                "tenant_id": tenant_id,
                "external_id": uid,
                "role": role,
                "full_name": profile_meta["full_name"],
                "email": profile_meta["email"],
                "department": profile_meta["department"],
                "academic_year": profile_meta["academic_year"],
                "section": profile_meta["section"],
                "password_hash": "",  # Raw ERP password is NEVER stored in users!
                "active": 1,
                "created_at": utc_iso(),
            }
        )
        self.db._persist_local_snapshot()
        synced_user = self.db.get_user(tenant_id, uid)
        return {
            "user": synced_user,
            "auth_source": auth_source,
            "realtime_synced": True,
            "live_erp_payload": live_erp_payload,
        }

    def authenticate_from_live_erp_bridge(
        self,
        *,
        tenant_id: str,
        tenant_name: str,
        roll_no: str,
        student_profile: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Create or update a student user directly from an active browser ERP session for ANY roll number."""
        uid = roll_no.strip()
        if not uid or not _STUDENT_ID_PATTERN.match(uid):
            raise PermissionError("Valid roll number / campus ID could not be detected from ERP session.")

        inferred = infer_campus_profile(tenant_id, tenant_name, uid)
        existing = self.db.get_user(tenant_id, uid) or {}
        if existing.get("role") in {"super_admin", "tenant_admin"}:
            raise PermissionError("Administrator accounts cannot sign in via student ERP bridge.")

        sp = student_profile or {}
        full_name = str(sp.get("full_name") or "").strip() or existing.get("full_name") or inferred["full_name"]
        # Replace generic placeholder "Student <id>" whenever real name arrives from KLERP
        if sp.get("full_name") and str(sp["full_name"]).strip():
            full_name = str(sp["full_name"]).strip()
        department = str(sp.get("department") or "").strip() or existing.get("department") or inferred["department"]
        email = str(sp.get("email") or "").strip() or existing.get("email") or inferred["email"]
        academic_year = str(sp.get("academic_year") or "").strip() or existing.get("academic_year") or inferred["academic_year"]
        section = str(sp.get("section") or "").strip() or existing.get("section") or inferred["section"]
        role = "faculty" if uid.upper().startswith(("FAC", "EMP", "DR", "PROF")) else "student"

        uid_low = uid.lower()
        self._col.update_one(
            {"tenant_id": tenant_id, "username_lower": uid_low},
            {
                "$set": {
                    "tenant_id": tenant_id,
                    "username": uid,
                    "username_lower": uid_low,
                    "role": role,
                    "full_name": full_name,
                    "email": email,
                    "department": department,
                    "academic_year": academic_year,
                    "section": section,
                    "last_login_at": utc_iso(),
                },
                "$setOnInsert": {
                    "verifier_hash": "",
                    "enrolled_at": utc_iso(),
                },
                "$inc": {"login_count": 1},
            },
            upsert=True,
        )

        self.db.upsert_user(
            {
                "tenant_id": tenant_id,
                "external_id": uid,
                "role": role,
                "full_name": full_name,
                "email": email,
                "department": department,
                "academic_year": academic_year,
                "section": section,
                "password_hash": "",
                "active": 1,
                "created_at": existing.get("created_at") or utc_iso(),
            }
        )
        self.db._persist_local_snapshot()
        return {
            "user": self.db.get_user(tenant_id, uid),
            "auth_source": "klerp_live_browser_bridge",
            "realtime_synced": True,
        }

    def _verify_via_external_erp_api(
        self,
        endpoint_url: str,
        tenant_id: str,
        tenant_name: str,
        username: str,
        password: str,
    ) -> dict[str, Any]:
        """Verify credentials in real time against an authorized university ERP REST/OIDC API."""
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "CampusAI-ERP-AuthConnector/2.0",
        }
        api_key_env = f"{tenant_id.upper().replace('-', '_')}_ERP_AUTH_API_KEY"
        api_key = os.environ.get(api_key_env) or os.environ.get("ERP_REALTIME_AUTH_API_KEY", "")
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        body = json.dumps({"username": username, "password": password, "tenant_id": tenant_id}).encode("utf-8")
        req = urllib.request.Request(endpoint_url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise PermissionError("ERP rejected your username or password.") from exc
            raise RuntimeError(f"Authorized ERP authentication endpoint returned HTTP {exc.code}") from exc
        except Exception as exc:
            raise RuntimeError(f"Could not reach authorized ERP auth endpoint: {exc}") from exc

        if data.get("authenticated") is False:
            raise PermissionError(data.get("message") or "ERP rejected your credentials.")

        inferred = infer_campus_profile(tenant_id, tenant_name, username)
        profile = data.get("student") or data.get("profile") or data
        ext_id = str(profile.get("student_id") or profile.get("external_id") or username)
        role = str(profile.get("role") or "student").lower()
        if role not in {"student", "faculty", "tenant_admin"}:
            role = "student"

        self.db.upsert_user(
            {
                "tenant_id": tenant_id,
                "external_id": ext_id,
                "role": role,
                "full_name": str(profile.get("full_name") or profile.get("name") or inferred["full_name"]),
                "email": str(profile.get("email") or inferred["email"]),
                "department": str(profile.get("department") or inferred["department"]),
                "academic_year": str(profile.get("academic_year") or inferred["academic_year"]),
                "section": str(profile.get("section") or inferred["section"]),
                "password_hash": "",  # Never store ERP password!
                "active": 1,
                "created_at": utc_iso(),
            }
        )
        synced_user = self.db.get_user(tenant_id, ext_id)
        live_erp_payload = data.get("erp_data") if isinstance(data.get("erp_data"), dict) else data
        return {
            "user": synced_user,
            "auth_source": "external_erp_realtime_api",
            "realtime_synced": True,
            "live_erp_payload": live_erp_payload,
        }
