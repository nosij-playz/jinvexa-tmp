"""PostgreSQL store for the Jinvexa Organisation / Enterprise Learning Layer."""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import json
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from psycopg2.extras import execute_values

from Connectors.jinvexa.db_config import postgres_db

logger = logging.getLogger("Connectors.jinvexa.org_store")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(val: str) -> str:
    return hashlib.sha256((val or "").encode("utf-8")).hexdigest()


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def _verify_password(password: str, stored: str) -> bool:
    if not stored or "$" not in stored:
        return False
    parts = stored.split("$")
    if len(parts) != 3 or parts[0] != "pbkdf2_sha256":
        return False
    _, salt, expected = parts
    calc = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000).hex()
    return hmac.compare_digest(calc, expected)


def _new_token(prefix: str = "jvx") -> Tuple[str, str, str]:
    raw = f"{prefix}_{secrets.token_urlsafe(24)}"
    return raw, _sha256(raw), raw[:12]


class OrgStore:
    def __init__(self) -> None:
        self._initialized = False

    def ensure_tables(self) -> None:
        if self._initialized:
            return
        ddl = """
        CREATE TABLE IF NOT EXISTS organisations (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            org_type TEXT NOT NULL DEFAULT 'company',
            domain TEXT NOT NULL DEFAULT '',
            contact_email TEXT NOT NULL DEFAULT '',
            plan TEXT NOT NULL DEFAULT 'standard',
            quota_users INTEGER NOT NULL DEFAULT 500,
            quota_courses INTEGER NOT NULL DEFAULT 100,
            status TEXT NOT NULL DEFAULT 'invited',
            logo_url TEXT NOT NULL DEFAULT '',
            onboarding_token_hash TEXT,
            onboarding_expires_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS org_units (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            name TEXT NOT NULL,
            parent_unit_id TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS org_memberships (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            username TEXT NOT NULL,
            email TEXT NOT NULL DEFAULT '',
            full_name TEXT NOT NULL DEFAULT '',
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'learner',
            category TEXT NOT NULL DEFAULT 'employee',
            external_id TEXT NOT NULL DEFAULT '',
            department TEXT NOT NULL DEFAULT '',
            scope_unit_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            scope_group_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_org_members_username ON org_memberships(username);
        CREATE INDEX IF NOT EXISTS idx_org_members_org ON org_memberships(org_id);
        CREATE INDEX IF NOT EXISTS idx_org_members_org_status_role ON org_memberships(org_id, status, role);
        CREATE TABLE IF NOT EXISTS org_groups (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            audience_type TEXT NOT NULL DEFAULT 'employee',
            unit_id TEXT,
            created_by TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS org_group_members (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            group_id TEXT NOT NULL,
            membership_id TEXT NOT NULL,
            added_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_org_group_mem_uniq ON org_group_members(group_id, membership_id);
        CREATE TABLE IF NOT EXISTS org_invitations (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            group_id TEXT,
            token_hash TEXT NOT NULL,
            token_prefix TEXT NOT NULL,
            label TEXT NOT NULL DEFAULT '',
            audience_type TEXT NOT NULL DEFAULT 'employee',
            required_fields JSONB NOT NULL DEFAULT '["full_name","email","department"]'::jsonb,
            expires_at TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            uses_count INTEGER NOT NULL DEFAULT 0,
            created_by TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS org_documents (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT 'General',
            course_type TEXT NOT NULL DEFAULT 'course',
            audience_type TEXT NOT NULL DEFAULT 'employee',
            doc_version INTEGER NOT NULL DEFAULT 1,
            file_path TEXT,
            filename TEXT,
            content TEXT NOT NULL DEFAULT '',
            doc_quality_status TEXT NOT NULL DEFAULT 'pending',
            doc_quality_score INTEGER,
            doc_quality_report JSONB,
            uploaded_by TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS org_courses (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            course_type TEXT NOT NULL DEFAULT 'course',
            audience_type TEXT NOT NULL DEFAULT 'employee',
            target_role TEXT NOT NULL DEFAULT '',
            duration_hours NUMERIC NOT NULL DEFAULT 4,
            level TEXT NOT NULL DEFAULT 'beginner',
            assessment_required BOOLEAN NOT NULL DEFAULT TRUE,
            reference_doc_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
            syllabus JSONB NOT NULL DEFAULT '{}'::jsonb,
            citations JSONB NOT NULL DEFAULT '[]'::jsonb,
            status TEXT NOT NULL DEFAULT 'draft',
            quality_score INTEGER,
            quality_report JSONB,
            created_by TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS org_course_assignments (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            course_id TEXT NOT NULL,
            target_type TEXT NOT NULL,
            target_value TEXT NOT NULL,
            start_date TEXT,
            end_date TEXT,
            mandatory BOOLEAN NOT NULL DEFAULT TRUE,
            status TEXT NOT NULL DEFAULT 'active',
            assigned_by TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS learning_events (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            course_id TEXT,
            event_type TEXT NOT NULL,
            duration_seconds INTEGER NOT NULL DEFAULT 0,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            ip_address TEXT NOT NULL DEFAULT '',
            device_info TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_learning_events_org_user_type_created
            ON learning_events(org_id, user_id, event_type, created_at DESC);
        CREATE TABLE IF NOT EXISTS org_access_tokens (
            id TEXT PRIMARY KEY,
            org_id TEXT NOT NULL,
            label TEXT NOT NULL,
            token_hash TEXT NOT NULL,
            token_prefix TEXT NOT NULL,
            scopes JSONB NOT NULL DEFAULT '["read:all"]'::jsonb,
            expires_at TEXT NOT NULL,
            revoked BOOLEAN NOT NULL DEFAULT FALSE,
            created_by TEXT,
            last_used_at TEXT,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id TEXT PRIMARY KEY,
            org_id TEXT,
            actor_id TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            actor_name TEXT NOT NULL DEFAULT '',
            action TEXT NOT NULL,
            resource_type TEXT NOT NULL DEFAULT '',
            resource_id TEXT NOT NULL DEFAULT '',
            details JSONB NOT NULL DEFAULT '{}'::jsonb,
            source TEXT NOT NULL DEFAULT 'ui',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_audit_logs_org_created ON audit_logs(org_id, created_at DESC);
        ALTER TABLE organisations ADD COLUMN IF NOT EXISTS logo_url TEXT NOT NULL DEFAULT '';
        """
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(ddl)
            conn.commit()
        self._initialized = True

    # ==================== AUDIT LOGS ====================

    def log_audit(
        self,
        actor_id: str,
        actor_role: str,
        action: str,
        org_id: Optional[str] = None,
        actor_name: str = "",
        resource_type: str = "",
        resource_id: str = "",
        details: Optional[Dict[str, Any]] = None,
        source: str = "ui",
    ) -> Dict[str, Any]:
        self.ensure_tables()
        aid = f"aud_{uuid.uuid4().hex[:12]}"
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO audit_logs (id, org_id, actor_id, actor_role, actor_name, action, resource_type, resource_id, details, source, created_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s)
                    """,
                    (aid, org_id, str(actor_id), actor_role, actor_name, action, resource_type, str(resource_id), json.dumps(details or {}), source, now),
                )
            conn.commit()
        return {"id": aid, "action": action, "created_at": now}

    def list_audit_logs(self, org_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                if org_id:
                    cur.execute(
                        "SELECT * FROM audit_logs WHERE org_id = %s ORDER BY created_at DESC LIMIT %s",
                        (org_id, limit),
                    )
                else:
                    cur.execute("SELECT * FROM audit_logs ORDER BY created_at DESC LIMIT %s", (limit,))
                return [dict(r) for r in cur.fetchall()]

    # ==================== ORGANISATIONS & ONBOARDING ====================

    def create_organisation(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.ensure_tables()
        oid = f"org_{uuid.uuid4().hex[:10]}"
        raw_tok, tok_hash, _ = _new_token("onb")
        days = int(payload.get("onboarding_expires_days") or 7)
        expires_at = (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO organisations (
                        id, name, org_type, domain, contact_email, plan, quota_users, quota_courses,
                        status, onboarding_token_hash, onboarding_expires_at, created_at, updated_at
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'invited',%s,%s,%s,%s)
                    """,
                    (
                        oid,
                        payload["name"].strip(),
                        payload.get("org_type") or "company",
                        payload.get("domain") or "",
                        payload.get("contact_email") or "",
                        payload.get("plan") or "standard",
                        int(payload.get("quota_users") or 500),
                        int(payload.get("quota_courses") or 100),
                        tok_hash,
                        expires_at,
                        now,
                        now,
                    ),
                )
            conn.commit()
        org = self.get_organisation(oid) or {"id": oid}
        org["onboarding_token"] = raw_tok
        return org

    def reissue_onboarding_token(self, org_id: str, expires_days: int = 7) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        raw_tok, tok_hash, _ = _new_token("onb")
        expires_at = (datetime.now(timezone.utc) + timedelta(days=expires_days)).isoformat()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE organisations SET onboarding_token_hash=%s, onboarding_expires_at=%s, updated_at=%s WHERE id=%s",
                    (tok_hash, expires_at, _now_iso(), org_id),
                )
                if cur.rowcount == 0:
                    return None
            conn.commit()
        return {"org_id": org_id, "onboarding_token": raw_tok, "expires_at": expires_at}

    def get_organisation(self, org_id: str) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM organisations WHERE id = %s", (org_id,))
                row = cur.fetchone()
        if not row:
            return None
        d = dict(row)
        d.pop("onboarding_token_hash", None)
        return d

    def update_organisation_profile(
        self,
        org_id: str,
        name: Optional[str] = None,
        logo_url: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        updates = ["updated_at=%s"]
        params: List[Any] = [_now_iso()]
        if name is not None and name.strip():
            updates.append("name=%s")
            params.append(name.strip())
        if logo_url is not None:
            updates.append("logo_url=%s")
            params.append(logo_url.strip())
        params.append(org_id)
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"UPDATE organisations SET {', '.join(updates)} WHERE id=%s",
                    tuple(params),
                )
                if cur.rowcount == 0:
                    return None
            conn.commit()
        return self.get_organisation(org_id)

    def set_organisation_status(self, org_id: str, status: str) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        allowed = {"active", "suspended", "expired", "invited"}
        st = (status or "").strip().lower()
        if st not in allowed:
            raise ValueError(f"Invalid status '{status}'. Must be one of {sorted(allowed)}.")
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE organisations SET status=%s, updated_at=%s WHERE id=%s",
                    (st, _now_iso(), org_id),
                )
                if cur.rowcount == 0:
                    return None
            conn.commit()
        return self.get_organisation(org_id)

    def get_org_by_onboarding_token(self, raw_token: str) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        tok_hash = _sha256(raw_token)
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM organisations WHERE onboarding_token_hash = %s", (tok_hash,))
                row = cur.fetchone()
        if not row:
            return None
        d = dict(row)
        exp = d.get("onboarding_expires_at")
        if exp and exp < _now_iso():
            return {"expired": True, "name": d.get("name")}
        d.pop("onboarding_token_hash", None)
        return d

    def complete_org_onboarding(
        self, raw_token: str, username: str, password: str, full_name: str, email: str
    ) -> Dict[str, Any]:
        self.ensure_tables()
        org = self.get_org_by_onboarding_token(raw_token)
        if not org:
            raise ValueError("Invalid onboarding token")
        if org.get("expired"):
            raise ValueError("Onboarding link has expired")
        org_id = org["id"]
        member = self.create_member(
            org_id=org_id,
            username=username,
            password=password,
            email=email,
            full_name=full_name,
            role="org_main_admin",
            category="staff",
        )
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE organisations SET status='active', onboarding_token_hash=NULL, updated_at=%s WHERE id=%s",
                    (_now_iso(), org_id),
                )
            conn.commit()
        return {"organisation": self.get_organisation(org_id), "admin": member}

    def platform_summary(self) -> Dict[str, Any]:
        """Aggregate counts ONLY — zero org member PII or course content exposed."""
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, name, org_type, domain, plan, status, quota_users, quota_courses, created_at FROM organisations ORDER BY created_at DESC")
                orgs = [dict(r) for r in cur.fetchall()]
                cur.execute("SELECT COUNT(*) AS cnt FROM users")
                personal_users = int(cur.fetchone()["cnt"])
                for o in orgs:
                    oid = o["id"]
                    cur.execute("SELECT COUNT(*) AS c FROM org_memberships WHERE org_id=%s AND role='org_sub_admin'", (oid,))
                    o["sub_admin_count"] = int(cur.fetchone()["c"])
                    cur.execute("SELECT COUNT(*) AS c FROM org_memberships WHERE org_id=%s AND role='learner'", (oid,))
                    o["learner_count"] = int(cur.fetchone()["c"])
                    cur.execute("SELECT COUNT(*) AS c FROM org_memberships WHERE org_id=%s AND status='active'", (oid,))
                    o["active_members"] = int(cur.fetchone()["c"])
                    cur.execute("SELECT COUNT(*) AS c FROM org_courses WHERE org_id=%s AND course_type='course'", (oid,))
                    o["course_count"] = int(cur.fetchone()["c"])
                    cur.execute("SELECT COUNT(*) AS c FROM org_courses WHERE org_id=%s AND course_type='training'", (oid,))
                    o["training_count"] = int(cur.fetchone()["c"])
                    cur.execute("SELECT COUNT(*) AS c FROM org_documents WHERE org_id=%s", (oid,))
                    o["document_count"] = int(cur.fetchone()["c"])
                    cur.execute("SELECT COUNT(*) AS c FROM org_access_tokens WHERE org_id=%s AND revoked=FALSE AND expires_at > %s", (oid, _now_iso()))
                    o["active_tokens"] = int(cur.fetchone()["c"])
        return {
            "total_organisations": len(orgs),
            "non_org_personal_users": personal_users,
            "organisations": orgs,
        }

    # ==================== MEMBERS & AUTH ====================

    def _safe_member(self, row: Dict[str, Any]) -> Dict[str, Any]:
        d = dict(row)
        d.pop("password_hash", None)
        return d

    def create_member(
        self,
        org_id: str,
        username: str,
        password: str,
        email: str = "",
        full_name: str = "",
        role: str = "learner",
        category: str = "employee",
        external_id: str = "",
        department: str = "",
        scope_unit_ids: Optional[List[str]] = None,
        scope_group_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        self.ensure_tables()
        mid = f"mem_{uuid.uuid4().hex[:10]}"
        uid = f"orgu_{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                # QTA-001: enforce user quota hard-block
                cur.execute("SELECT quota_users, status FROM organisations WHERE id = %s", (org_id,))
                org_row = cur.fetchone()
                if not org_row:
                    raise ValueError("Organisation not found")
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM org_memberships WHERE org_id = %s AND status != 'removed'",
                    (org_id,),
                )
                cnt = int(cur.fetchone()["cnt"] or 0)
                if cnt >= int(org_row["quota_users"] or 500):
                    raise ValueError(f"QUOTA_USERS_EXCEEDED: Organisation user quota reached ({cnt}/{org_row['quota_users']}).")
                cur.execute(
                    """
                    INSERT INTO org_memberships (
                        id, org_id, user_id, username, email, full_name, password_hash,
                        role, category, external_id, department, scope_unit_ids, scope_group_ids,
                        status, created_at, updated_at
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,'active',%s,%s)
                    """,
                    (
                        mid, org_id, uid, username.strip(), email.strip(), full_name.strip(),
                        _hash_password(password), role, category or "employee", external_id, department,
                        json.dumps(scope_unit_ids or []), json.dumps(scope_group_ids or []), now, now,
                    ),
                )
                # Keep the displayed group scope and the actual group roster in sync.
                # Sub-admin member lists are joined through org_group_members, so
                # storing scope_group_ids alone would create an invisible learner.
                group_ids = list(dict.fromkeys(scope_group_ids or []))
                if group_ids:
                    cur.execute(
                        "SELECT id FROM org_groups WHERE org_id=%s AND id = ANY(%s)",
                        (org_id, group_ids),
                    )
                    valid_group_ids = {row["id"] for row in cur.fetchall()}
                    if valid_group_ids != set(group_ids):
                        raise ValueError("One or more selected groups do not belong to this organisation")
                    for group_id in group_ids:
                        cur.execute(
                            "INSERT INTO org_group_members (id, org_id, group_id, membership_id, added_at) VALUES (%s,%s,%s,%s,%s)",
                            (f"gm_{uuid.uuid4().hex[:10]}", org_id, group_id, mid, now),
                        )
            conn.commit()
        return self.get_member(org_id, mid) or {"id": mid, "username": username}

    def authenticate_member(self, username: str, password: str, allowed_roles: Optional[List[str]] = None) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT m.*, o.status AS org_status
                    FROM org_memberships m
                    JOIN organisations o ON o.id = m.org_id
                    WHERE m.username = %s AND m.status = 'active'
                    """,
                    (username.strip(),),
                )
                row = cur.fetchone()
        if not row:
            return None
        if str(row.get("org_status") or "").lower() in ("suspended", "expired"):
            return None
        d = dict(row)
        if not _verify_password(password, d.get("password_hash") or ""):
            return None
        if allowed_roles and d.get("role") not in allowed_roles:
            return None
        # Ensure organisation is active
        org = self.get_organisation(d["org_id"])
        if not org or org.get("status") not in ("active", "invited"):
            return None
        safe = self._safe_member(d)
        safe["org_name"] = org.get("name", "")
        safe["org_logo_url"] = org.get("logo_url", "")
        return safe

    def get_member(self, org_id: str, membership_id: str) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM org_memberships WHERE org_id=%s AND id=%s", (org_id, membership_id))
                row = cur.fetchone()
        return self._safe_member(dict(row)) if row else None

    def list_members(self, org_id: str, scope_group_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                if scope_group_ids is not None:
                    if not scope_group_ids:
                        return []
                    cur.execute(
                        """
                        SELECT DISTINCT m.* FROM org_memberships m
                        JOIN org_group_members gm ON gm.membership_id = m.id
                        WHERE m.org_id = %s AND gm.group_id = ANY(%s)
                        ORDER BY m.created_at DESC
                        """,
                        (org_id, scope_group_ids),
                    )
                else:
                    cur.execute("SELECT * FROM org_memberships WHERE org_id=%s ORDER BY created_at DESC", (org_id,))
                return [self._safe_member(dict(r)) for r in cur.fetchall()]

    def delete_member(self, org_id: str, membership_id: str) -> bool:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM org_group_members WHERE org_id=%s AND membership_id=%s", (org_id, membership_id))
                cur.execute("DELETE FROM org_memberships WHERE org_id=%s AND id=%s AND role <> 'org_main_admin'", (org_id, membership_id))
                ok = cur.rowcount > 0
            conn.commit()
        return ok

    def import_members_csv(self, org_id: str, csv_text: str, default_password: str = "Welcome@123") -> Dict[str, Any]:
        """Bulk import members from CSV using batched execute_values (250 rows/batch) with per-row fallback on errors."""
        self.ensure_tables()
        reader = csv.DictReader(io.StringIO(csv_text.strip()))
        created: List[Dict[str, Any]] = []
        errors: List[Dict[str, Any]] = []
        now = _now_iso()
        batch_size = 250
        insert_batch_sql = """
            INSERT INTO org_memberships (
                id, org_id, user_id, username, email, full_name, password_hash,
                role, category, external_id, department, scope_unit_ids, scope_group_ids,
                status, created_at, updated_at
            ) VALUES %s
            RETURNING *
        """
        insert_one_sql = """
            INSERT INTO org_memberships (
                id, org_id, user_id, username, email, full_name, password_hash,
                role, category, external_id, department, scope_unit_ids, scope_group_ids,
                status, created_at, updated_at
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'[]'::jsonb,'[]'::jsonb,'active',%s,%s)
            RETURNING *
        """
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT quota_users, status FROM organisations WHERE id = %s", (org_id,))
                org_row = cur.fetchone()
                if not org_row:
                    raise ValueError("Organisation not found")
                quota_limit = int(org_row["quota_users"] or 500)
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM org_memberships WHERE org_id = %s AND status != 'removed'",
                    (org_id,),
                )
                current_count = int(cur.fetchone()["cnt"] or 0)
                pending: List[Tuple[int, str, Tuple[Any, ...]]] = []

                def _flush_batch(batch: List[Tuple[int, str, Tuple[Any, ...]]]) -> None:
                    nonlocal current_count
                    if not batch:
                        return
                    try:
                        cur.execute("SAVEPOINT csv_batch")
                        rows = execute_values(
                            cur,
                            insert_batch_sql,
                            [item[2] for item in batch],
                            template="(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'[]'::jsonb,'[]'::jsonb,'active',%s,%s)",
                            page_size=batch_size,
                            fetch=True,
                        )
                        cur.execute("RELEASE SAVEPOINT csv_batch")
                        current_count += len(rows)
                        created.extend(self._safe_member(dict(r)) for r in rows)
                    except Exception:
                        cur.execute("ROLLBACK TO SAVEPOINT csv_batch")
                        cur.execute("RELEASE SAVEPOINT csv_batch")
                        for row_idx, row_user, params in batch:
                            savepoint = f"csv_row_{row_idx}"
                            try:
                                cur.execute(f"SAVEPOINT {savepoint}")
                                cur.execute(insert_one_sql, params)
                                inserted = cur.fetchone()
                                cur.execute(f"RELEASE SAVEPOINT {savepoint}")
                                current_count += 1
                                created.append(self._safe_member(dict(inserted)))
                            except Exception as exc:
                                cur.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                                cur.execute(f"RELEASE SAVEPOINT {savepoint}")
                                errors.append({"row": row_idx, "username": row_user, "error": str(exc)})

                for idx, row in enumerate(reader, start=2):
                    username = (row.get("username") or row.get("email") or "").strip()
                    if not username:
                        errors.append({"row": idx, "error": "Missing username/email"})
                        continue
                    if current_count + len(pending) >= quota_limit:
                        errors.append({
                            "row": idx,
                            "username": username,
                            "error": f"QUOTA_USERS_EXCEEDED: Organisation user quota reached ({current_count}/{quota_limit}).",
                        })
                        continue
                    password = (row.get("password") or default_password).strip()
                    role = (row.get("role") or "learner").strip()
                    if role not in ("learner", "org_sub_admin", "org_viewer"):
                        role = "learner"
                    email = (row.get("email") or "").strip()
                    full_name = (row.get("full_name") or row.get("name") or username).strip()
                    category = (row.get("category") or "employee").strip()
                    external_id = (row.get("external_id") or "").strip()
                    department = (row.get("department") or "").strip()
                    mid = f"mem_{uuid.uuid4().hex[:10]}"
                    uid = f"orgu_{uuid.uuid4().hex[:10]}"
                    params = (
                        mid, org_id, uid, username, email, full_name,
                        _hash_password(password), role, category or "employee",
                        external_id, department, now, now,
                    )
                    pending.append((idx, username, params))
                    if len(pending) >= batch_size:
                        _flush_batch(pending)
                        pending = []
                if pending:
                    _flush_batch(pending)
            conn.commit()
        return {"imported_count": len(created), "error_count": len(errors), "created": created, "errors": errors}

    # ==================== UNITS, GROUPS & INVITATIONS ====================

    def create_unit(self, org_id: str, name: str, parent_unit_id: Optional[str] = None) -> Dict[str, Any]:
        self.ensure_tables()
        uid = f"unit_{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("INSERT INTO org_units (id, org_id, name, parent_unit_id, created_at) VALUES (%s,%s,%s,%s,%s)",
                            (uid, org_id, name.strip(), parent_unit_id, now))
            conn.commit()
        return {"id": uid, "org_id": org_id, "name": name.strip(), "parent_unit_id": parent_unit_id, "created_at": now}

    def list_units(self, org_id: str) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM org_units WHERE org_id=%s ORDER BY created_at DESC", (org_id,))
                return [dict(r) for r in cur.fetchall()]

    def create_group(self, org_id: str, name: str, description: str = "", audience_type: str = "employee",
                     unit_id: Optional[str] = None, created_by: str = "") -> Dict[str, Any]:
        self.ensure_tables()
        gid = f"grp_{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO org_groups (id, org_id, name, description, audience_type, unit_id, created_by, created_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
                    (gid, org_id, name.strip(), description.strip(), audience_type or "employee", unit_id, created_by, now),
                )
            conn.commit()
        return {"id": gid, "org_id": org_id, "name": name.strip(), "description": description, "audience_type": audience_type, "member_count": 0, "created_at": now}

    def list_groups(self, org_id: str, scope_group_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                if scope_group_ids is not None:
                    if not scope_group_ids:
                        return []
                    cur.execute("SELECT * FROM org_groups WHERE org_id=%s AND id = ANY(%s) ORDER BY created_at DESC", (org_id, scope_group_ids))
                else:
                    cur.execute("SELECT * FROM org_groups WHERE org_id=%s ORDER BY created_at DESC", (org_id,))
                groups = [dict(r) for r in cur.fetchall()]
                for g in groups:
                    cur.execute("SELECT COUNT(*) AS c FROM org_group_members WHERE group_id=%s", (g["id"],))
                    g["member_count"] = int(cur.fetchone()["c"])
                return groups

    def add_group_member(self, org_id: str, group_id: str, membership_id: str) -> Dict[str, Any]:
        self.ensure_tables()
        gmid = f"gm_{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO org_group_members (id, org_id, group_id, membership_id, added_at) VALUES (%s,%s,%s,%s,%s) ON CONFLICT (group_id, membership_id) DO NOTHING",
                    (gmid, org_id, group_id, membership_id, now),
                )
            conn.commit()
        return {"group_id": group_id, "membership_id": membership_id, "status": "added"}

    def create_invitation(
        self, org_id: str, label: str, group_id: Optional[str] = None, audience_type: str = "employee",
        required_fields: Optional[List[str]] = None, expires_days: int = 14, created_by: str = "",
    ) -> Dict[str, Any]:
        self.ensure_tables()
        iid = f"inv_{uuid.uuid4().hex[:10]}"
        raw_tok, tok_hash, prefix = _new_token("inv")
        expires_at = (datetime.now(timezone.utc) + timedelta(days=expires_days)).isoformat()
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO org_invitations (id, org_id, group_id, token_hash, token_prefix, label, audience_type, required_fields, expires_at, status, uses_count, created_by, created_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,'active',0,%s,%s)
                    """,
                    (iid, org_id, group_id, tok_hash, prefix, label, audience_type, json.dumps(required_fields or ["full_name", "email", "department"]), expires_at, created_by, now),
                )
            conn.commit()
        return {"id": iid, "org_id": org_id, "group_id": group_id, "label": label, "token": raw_tok, "token_prefix": prefix, "expires_at": expires_at, "status": "active"}

    def list_invitations(self, org_id: str) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, org_id, group_id, token_prefix, label, audience_type, required_fields, expires_at, status, uses_count, created_by, created_at FROM org_invitations WHERE org_id=%s ORDER BY created_at DESC", (org_id,))
                return [dict(r) for r in cur.fetchall()]

    def revoke_invitation(self, org_id: str, invite_id: str) -> bool:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE org_invitations SET status='revoked' WHERE org_id=%s AND id=%s", (org_id, invite_id))
                ok = cur.rowcount > 0
            conn.commit()
        return ok

    def get_invitation_by_token(self, raw_token: str) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM org_invitations WHERE token_hash=%s", (_sha256(raw_token),))
                row = cur.fetchone()
        if not row:
            return None
        d = dict(row)
        d.pop("token_hash", None)
        org = self.get_organisation(d["org_id"])
        d["org_name"] = org.get("name", "") if org else ""
        if d.get("status") != "active" or (d.get("expires_at") and d["expires_at"] < _now_iso()):
            d["usable"] = False
        else:
            d["usable"] = True
        return d

    def register_via_invitation(self, raw_token: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        inv = self.get_invitation_by_token(raw_token)
        if not inv or not inv.get("usable"):
            raise ValueError("Invitation link is invalid, revoked, or expired")
        m = self.create_member(
            org_id=inv["org_id"],
            username=payload["username"],
            password=payload["password"],
            email=payload.get("email", ""),
            full_name=payload.get("full_name", payload["username"]),
            role="learner",
            category=payload.get("category") or inv.get("audience_type") or "employee",
            external_id=payload.get("external_id", ""),
            department=payload.get("department", ""),
        )
        if inv.get("group_id"):
            self.add_group_member(inv["org_id"], inv["group_id"], m["id"])
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE org_invitations SET uses_count = uses_count + 1 WHERE id=%s", (inv["id"],))
            conn.commit()
        return m

    # ==================== DOCUMENTS, COURSES & ASSIGNMENTS ====================

    def create_document(self, org_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.ensure_tables()
        did = f"odoc_{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO org_documents (
                        id, org_id, title, description, category, course_type, audience_type,
                        doc_version, file_path, filename, content, doc_quality_status, uploaded_by, created_at, updated_at
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'passed',%s,%s,%s)
                    """,
                    (
                        did, org_id, payload["title"], payload.get("description", ""), payload.get("category", "General"),
                        payload.get("course_type", "course"), payload.get("audience_type", "employee"),
                        int(payload.get("doc_version") or 1), payload.get("file_path"), payload.get("filename"),
                        payload.get("content", ""), payload.get("uploaded_by", ""), now, now,
                    ),
                )
            conn.commit()
        return self.get_document(org_id, did) or {"id": did}

    def get_document(self, org_id: str, doc_id: str) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM org_documents WHERE org_id=%s AND id=%s", (org_id, doc_id))
                row = cur.fetchone()
        return dict(row) if row else None

    def list_documents(self, org_id: str) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, org_id, title, description, category, course_type, audience_type, doc_version, filename, doc_quality_status, doc_quality_score, uploaded_by, created_at, updated_at FROM org_documents WHERE org_id=%s ORDER BY created_at DESC", (org_id,))
                return [dict(r) for r in cur.fetchall()]

    def create_org_course(self, org_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.ensure_tables()
        cid = f"ocrs_{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                # QTA-002: enforce course quota hard-block
                cur.execute("SELECT quota_courses FROM organisations WHERE id = %s", (org_id,))
                org_row = cur.fetchone()
                if not org_row:
                    raise ValueError("Organisation not found")
                cur.execute("SELECT COUNT(*) AS cnt FROM org_courses WHERE org_id = %s", (org_id,))
                cnt = int(cur.fetchone()["cnt"] or 0)
                if cnt >= int(org_row["quota_courses"] or 100):
                    raise ValueError(f"QUOTA_COURSES_EXCEEDED: Organisation course quota reached ({cnt}/{org_row['quota_courses']}).")
                cur.execute(
                    """
                    INSERT INTO org_courses (
                        id, org_id, title, description, course_type, audience_type, target_role,
                        duration_hours, level, assessment_required, reference_doc_ids, syllabus, citations,
                        status, created_by, created_at, updated_at
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s::jsonb,%s::jsonb,%s,%s,%s,%s)
                    """,
                    (
                        cid, org_id, payload["title"], payload.get("description", ""),
                        payload.get("course_type", "course"), payload.get("audience_type", "employee"),
                        payload.get("target_role", ""), float(payload.get("duration_hours") or 4),
                        payload.get("level", "beginner"), bool(payload.get("assessment_required", True)),
                        json.dumps(payload.get("reference_doc_ids") or []),
                        json.dumps(payload.get("syllabus") or {}),
                        json.dumps(payload.get("citations") or []),
                        payload.get("status", "pending_approval"),
                        payload.get("created_by", ""), now, now,
                    ),
                )
            conn.commit()
        return self.get_org_course(org_id, cid) or {"id": cid}

    def get_org_course(self, org_id: str, course_id: str) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM org_courses WHERE org_id=%s AND id=%s", (org_id, course_id))
                row = cur.fetchone()
        return dict(row) if row else None

    def list_org_courses(self, org_id: str) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT * FROM org_courses WHERE org_id=%s ORDER BY created_at DESC", (org_id,))
                return [dict(r) for r in cur.fetchall()]

    def publish_org_course(self, org_id: str, course_id: str) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE org_courses SET status='published', updated_at=%s WHERE org_id=%s AND id=%s", (_now_iso(), org_id, course_id))
                if cur.rowcount == 0:
                    return None
            conn.commit()
        return self.get_org_course(org_id, course_id)

    def create_assignment(self, org_id: str, course_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.ensure_tables()
        aid = f"asgn_{uuid.uuid4().hex[:10]}"
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO org_course_assignments (id, org_id, course_id, target_type, target_value, start_date, end_date, mandatory, status, assigned_by, created_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,'active',%s,%s)
                    """,
                    (
                        aid, org_id, course_id, payload["target_type"], payload["target_value"],
                        payload.get("start_date"), payload.get("end_date"),
                        bool(payload.get("mandatory", True)), payload.get("assigned_by", ""), now,
                    ),
                )
            conn.commit()
        return {"id": aid, "org_id": org_id, "course_id": course_id, "status": "active", **payload}

    def list_assignments(self, org_id: str, scope_group_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT a.*, c.title AS course_title, c.course_type, c.status AS course_status
                    FROM org_course_assignments a
                    LEFT JOIN org_courses c ON c.id = a.course_id
                    WHERE a.org_id=%s
                      AND (%s::text[] IS NULL OR
                           (a.target_type='group' AND a.target_value=ANY(%s)) OR
                           (a.target_type='member' AND a.target_value IN (
                             SELECT gm.membership_id FROM org_group_members gm
                             WHERE gm.org_id=a.org_id AND gm.group_id=ANY(%s)
                           )))
                    ORDER BY a.created_at DESC
                    """,
                    (org_id, scope_group_ids, scope_group_ids or [], scope_group_ids or []),
                )
                return [dict(r) for r in cur.fetchall()]

    def list_learner_assignments(self, org_id: str, user_id: str, membership_id: str, category: str) -> List[Dict[str, Any]]:
        """Return ONLY published, active assignments permitted for this specific org learner."""
        self.ensure_tables()
        today = datetime.now(timezone.utc).date().isoformat()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT group_id FROM org_group_members WHERE org_id=%s AND membership_id=%s", (org_id, membership_id))
                group_ids = [r["group_id"] for r in cur.fetchall()]
                cur.execute(
                    """
                    SELECT a.*, c.title, c.description, c.course_type, c.level, c.duration_hours, c.syllabus, c.citations
                    FROM org_course_assignments a
                    JOIN org_courses c ON c.id = a.course_id
                    WHERE a.org_id=%s AND c.status='published'
                      AND a.status='active'
                      AND (
                        (a.target_type='member' AND a.target_value IN (%s, %s))
                        OR (a.target_type='category' AND lower(a.target_value)=lower(%s))
                        OR (a.target_type='group' AND a.target_value = ANY(%s))
                      )
                    ORDER BY a.created_at DESC
                    """,
                    (org_id, user_id, membership_id, category or "", group_ids or ["__none__"]),
                )
                rows = [dict(r) for r in cur.fetchall()]
        for r in rows:
            r["is_expired"] = bool(r.get("end_date") and r["end_date"] < today)
        return rows

    # ==================== EVENTS, REPORTS & RISK SIGNALS ====================

    def record_event(self, org_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.ensure_tables()
        eid = f"evt_{uuid.uuid4().hex[:12]}"
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO learning_events (id, org_id, user_id, course_id, event_type, duration_seconds, metadata, ip_address, device_info, created_at)
                    VALUES (%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s)
                    """,
                    (
                        eid, org_id, str(payload.get("user_id", "")), payload.get("course_id"),
                        payload.get("event_type", "view"), int(payload.get("duration_seconds") or 0),
                        json.dumps(payload.get("metadata") or {}), payload.get("ip_address", ""),
                        payload.get("device_info", ""), now,
                    ),
                )
            conn.commit()
        return {"id": eid, "org_id": org_id, "created_at": now}

    def reports_overview(self, org_id: str, scope_group_ids: Optional[List[str]] = None) -> Dict[str, Any]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                if scope_group_ids is None:
                    cur.execute("SELECT COUNT(*) AS c FROM org_memberships WHERE org_id=%s AND role='learner'", (org_id,))
                elif scope_group_ids:
                    cur.execute("SELECT COUNT(DISTINCT m.id) AS c FROM org_memberships m JOIN org_group_members gm ON gm.membership_id=m.id WHERE m.org_id=%s AND gm.org_id=%s AND gm.group_id=ANY(%s) AND m.role='learner'", (org_id, org_id, scope_group_ids))
                else:
                    cur.execute("SELECT 0 AS c")
                learners = int(cur.fetchone()["c"])
                if scope_group_ids is None:
                    cur.execute("SELECT COUNT(*) AS c FROM org_memberships WHERE org_id=%s AND role='org_sub_admin'", (org_id,))
                elif scope_group_ids:
                    cur.execute("SELECT COUNT(DISTINCT m.id) AS c FROM org_memberships m JOIN org_group_members gm ON gm.membership_id=m.id WHERE m.org_id=%s AND gm.org_id=%s AND gm.group_id=ANY(%s) AND m.role='org_sub_admin'", (org_id, org_id, scope_group_ids))
                else:
                    cur.execute("SELECT 0 AS c")
                sub_admins = int(cur.fetchone()["c"])
                cur.execute("SELECT COUNT(*) AS c FROM org_courses WHERE org_id=%s", (org_id,))
                courses = int(cur.fetchone()["c"])
                cur.execute("SELECT COUNT(*) AS c FROM org_courses WHERE org_id=%s AND status='published'", (org_id,))
                published = int(cur.fetchone()["c"])
                event_scope = ""
                event_params: tuple = ()
                if scope_group_ids is not None:
                    if scope_group_ids:
                        event_scope = " AND user_id IN (SELECT m.user_id FROM org_memberships m JOIN org_group_members gm ON gm.membership_id=m.id WHERE m.org_id=%s AND gm.org_id=%s AND gm.group_id=ANY(%s))"
                        event_params = (org_id, org_id, scope_group_ids)
                    else:
                        event_scope = " AND FALSE"
                cur.execute("SELECT COUNT(*) AS c, COALESCE(SUM(duration_seconds), 0) AS s FROM learning_events WHERE org_id=%s" + event_scope, (org_id, *event_params))
                ev = cur.fetchone()
                total_events = int(ev["c"])
                total_minutes = round(int(ev["s"]) / 60.0, 1)
                cur.execute("SELECT COUNT(*) AS c FROM learning_events WHERE org_id=%s AND event_type='lesson_completed'" + event_scope, (org_id, *event_params))
                completions = int(cur.fetchone()["c"])
                if scope_group_ids is None:
                    cur.execute("SELECT COUNT(*) AS c FROM org_course_assignments WHERE org_id=%s AND status='active'", (org_id,))
                elif scope_group_ids:
                    cur.execute("SELECT COUNT(*) AS c FROM org_course_assignments a WHERE a.org_id=%s AND a.status='active' AND ((a.target_type='group' AND a.target_value=ANY(%s)) OR (a.target_type='member' AND a.target_value IN (SELECT gm.membership_id FROM org_group_members gm WHERE gm.org_id=%s AND gm.group_id=ANY(%s))))", (org_id, scope_group_ids, org_id, scope_group_ids))
                else:
                    cur.execute("SELECT 0 AS c")
                active_assignments = int(cur.fetchone()["c"])
        return {
            "org_id": org_id,
            "learners": learners,
            "sub_admins": sub_admins,
            "courses_total": courses,
            "courses_published": published,
            "active_assignments": active_assignments,
            "total_events": total_events,
            "total_time_minutes": total_minutes,
            "lesson_completions": completions,
        }

    def compute_risk_signals(self, org_id: str, scope_group_ids: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """Generate explainable, auditable RISK SIGNALS (never definitive cheating verdicts)."""
        self.ensure_tables()
        signals: List[Dict[str, Any]] = []
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                if scope_group_ids is None:
                    cur.execute("SELECT user_id, event_type, ip_address, device_info, created_at FROM learning_events WHERE org_id=%s ORDER BY created_at DESC LIMIT 500", (org_id,))
                elif scope_group_ids:
                    cur.execute("SELECT e.user_id, e.event_type, e.ip_address, e.device_info, e.created_at FROM learning_events e WHERE e.org_id=%s AND e.user_id IN (SELECT m.user_id FROM org_memberships m JOIN org_group_members gm ON gm.membership_id=m.id WHERE m.org_id=%s AND gm.org_id=%s AND gm.group_id=ANY(%s)) ORDER BY e.created_at DESC LIMIT 500", (org_id, org_id, org_id, scope_group_ids))
                else:
                    return []
                rows = [dict(r) for r in cur.fetchall()]
        by_user: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            by_user.setdefault(r["user_id"], []).append(r)

        for uid, evs in by_user.items():
            ips = {e["ip_address"] for e in evs if e.get("ip_address")}
            devices = {e["device_info"] for e in evs if e.get("device_info")}
            tab_blurs = sum(1 for e in evs if e.get("event_type") == "tab_blur")
            attempts = sum(1 for e in evs if e.get("event_type") == "assessment_attempt")
            if len(ips) >= 3:
                signals.append({
                    "user_id": uid,
                    "signal_type": "multiple_ips",
                    "severity": "medium",
                    "label": "Risk Signal: Multiple IP addresses observed",
                    "evidence": f"{len(ips)} distinct IP addresses across recent activity.",
                })
            if len(devices) >= 3:
                signals.append({
                    "user_id": uid,
                    "signal_type": "multiple_devices",
                    "severity": "low",
                    "label": "Risk Signal: Multiple device profiles",
                    "evidence": f"{len(devices)} distinct device signatures logged.",
                })
            if tab_blurs >= 5:
                signals.append({
                    "user_id": uid,
                    "signal_type": "tab_switching",
                    "severity": "medium",
                    "label": "Risk Signal: Elevated tab/window switching",
                    "evidence": f"{tab_blurs} tab blur events recorded during study/assessment.",
                })
            if attempts >= 4:
                signals.append({
                    "user_id": uid,
                    "signal_type": "repeated_attempts",
                    "severity": "low",
                    "label": "Risk Signal: Repeated assessment attempts",
                    "evidence": f"{attempts} assessment attempts logged.",
                })
        return signals

    def member_detailed_report(self, org_id: str, membership_id: str) -> Optional[Dict[str, Any]]:
        """Return a complete per-candidate report: profile, groups, assignments, engagement, gaps & risk signals."""
        self.ensure_tables()
        member = self.get_member(org_id, membership_id)
        if not member:
            return None
        uid = member["user_id"]
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT g.id, g.name, g.audience_type
                    FROM org_groups g
                    JOIN org_group_members gm ON gm.group_id = g.id
                    WHERE g.org_id=%s AND gm.membership_id=%s
                    """,
                    (org_id, membership_id),
                )
                groups = [dict(r) for r in cur.fetchall()]
                cur.execute(
                    "SELECT * FROM learning_events WHERE org_id=%s AND user_id=%s ORDER BY created_at DESC LIMIT 200",
                    (org_id, uid),
                )
                events = [dict(r) for r in cur.fetchall()]

        assignments = self.list_learner_assignments(org_id, uid, membership_id, member.get("category") or "")
        total_seconds = sum(int(e.get("duration_seconds") or 0) for e in events)
        login_count = sum(1 for e in events if e.get("event_type") == "login")
        views = sum(1 for e in events if e.get("event_type") == "view")
        completions = sum(1 for e in events if e.get("event_type") == "lesson_completed")
        attempts = sum(1 for e in events if e.get("event_type") == "assessment_attempt")
        tab_blurs = sum(1 for e in events if e.get("event_type") == "tab_blur")
        ips = sorted({e.get("ip_address") for e in events if e.get("ip_address")})
        devices = sorted({e.get("device_info") for e in events if e.get("device_info")})
        active_days = sorted({str(e.get("created_at") or "")[:10] for e in events if e.get("created_at")})

        # Expected vs actual engagement
        expected_minutes = sum(float(a.get("duration_hours") or 4) * 60 for a in assignments)
        actual_minutes = round(total_seconds / 60.0, 1)

        # Explainable strengths, weaknesses & learning gaps
        strengths: List[str] = []
        weaknesses: List[str] = []
        learning_gaps: List[str] = []
        if completions >= 3:
            strengths.append(f"Consistent lesson completion ({completions} completed).")
        if len(active_days) >= 3:
            strengths.append(f"Steady engagement across {len(active_days)} active days.")
        if attempts >= 1 and tab_blurs <= 1:
            strengths.append("Focused assessment session behaviour.")
        if not strengths and (views > 0 or completions > 0):
            strengths.append("Actively started assigned learning material.")

        if assignments and completions == 0:
            weaknesses.append("Assigned courses/training have not recorded any lesson completions yet.")
        if expected_minutes > 0 and actual_minutes < (expected_minutes * 0.25):
            weaknesses.append(f"Time spent ({actual_minutes}m) is well below expected ({round(expected_minutes)}m).")
        if tab_blurs >= 5:
            weaknesses.append(f"Frequent context switching ({tab_blurs} tab blur events).")

        for a in assignments:
            if a.get("is_expired"):
                learning_gaps.append(f"Overdue/expired assignment: {a.get('title') or a.get('course_id')}")
            elif completions == 0:
                learning_gaps.append(f"Not yet completed: {a.get('title') or a.get('course_id')}")

        all_signals = self.compute_risk_signals(org_id)
        member_signals = [s for s in all_signals if s.get("user_id") == uid]

        return {
            "member": member,
            "groups": groups,
            "assignments": assignments,
            "engagement": {
                "total_events": len(events),
                "login_count": login_count,
                "content_views": views,
                "lesson_completions": completions,
                "assessment_attempts": attempts,
                "tab_blur_events": tab_blurs,
                "actual_minutes": actual_minutes,
                "expected_minutes": round(expected_minutes, 1),
                "active_days_count": len(active_days),
                "distinct_ips": ips,
                "distinct_devices": devices,
            },
            "strengths": strengths,
            "weaknesses": weaknesses,
            "learning_gaps": learning_gaps,
            "risk_signals": member_signals,
            "recent_events": events[:20],
        }

    # ==================== ORG ACCESS TOKENS (PLATFORM ADMIN GATE) ====================

    def create_access_token(self, org_id: str, label: str, scopes: Optional[List[str]] = None,
                            expires_hours: int = 24, expires_at: Optional[str] = None,
                            created_by: str = "") -> Dict[str, Any]:
        self.ensure_tables()
        tid = f"otk_{uuid.uuid4().hex[:10]}"
        raw_tok, tok_hash, prefix = _new_token("orgtok")
        now_dt = datetime.now(timezone.utc)
        if expires_at:
            raw_exp = str(expires_at).strip()
            if len(raw_exp) == 10 and raw_exp[4] == "-" and raw_exp[7] == "-":
                exp_dt = datetime.fromisoformat(f"{raw_exp}T23:59:59+00:00")
            else:
                exp_dt = datetime.fromisoformat(raw_exp.replace("Z", "+00:00"))
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
            if exp_dt <= now_dt:
                raise ValueError("Expiry date must be in the future.")
            resolved_expires_at = exp_dt.isoformat()
        else:
            resolved_expires_at = (now_dt + timedelta(hours=max(1, expires_hours))).isoformat()
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO org_access_tokens (id, org_id, label, token_hash, token_prefix, scopes, expires_at, revoked, created_by, created_at)
                    VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s,FALSE,%s,%s)
                    """,
                    (tid, org_id, label.strip(), tok_hash, prefix, json.dumps(scopes or ["read:all"]), resolved_expires_at, created_by, now),
                )
            conn.commit()
        return {"id": tid, "org_id": org_id, "label": label, "token": raw_tok, "token_prefix": prefix, "scopes": scopes or ["read:all"], "expires_at": resolved_expires_at, "revoked": False}

    def list_access_tokens(self, org_id: str) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id, org_id, label, token_prefix, scopes, expires_at, revoked, created_by, last_used_at, created_at FROM org_access_tokens WHERE org_id=%s ORDER BY created_at DESC", (org_id,))
                rows = [dict(r) for r in cur.fetchall()]
        now = _now_iso()
        for r in rows:
            r["is_expired"] = bool(r.get("expires_at") and r["expires_at"] < now)
        return rows

    def revoke_access_token(self, org_id: str, token_id: str) -> bool:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE org_access_tokens SET revoked=TRUE WHERE org_id=%s AND id=%s", (org_id, token_id))
                ok = cur.rowcount > 0
            conn.commit()
        return ok

    def verify_access_token(self, org_id: str, raw_token: str) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        tok_hash = _sha256(raw_token)
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM org_access_tokens WHERE org_id=%s AND token_hash=%s AND revoked=FALSE AND expires_at > %s",
                    (org_id, tok_hash, now),
                )
                row = cur.fetchone()
                if not row:
                    return None
                d = dict(row)
                cur.execute("UPDATE org_access_tokens SET last_used_at=%s WHERE id=%s", (now, d["id"]))
            conn.commit()
        d.pop("token_hash", None)
        return d

    # ==================== AIRFLOW EXPIRY & LIFECYCLE ====================

    def run_lifecycle_expiry(self) -> Dict[str, Any]:
        """Called daily at 12:00 AM by Airflow DAG org_expiry_and_lifecycle."""
        self.ensure_tables()
        now = _now_iso()
        today = datetime.now(timezone.utc).date().isoformat()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE org_access_tokens SET revoked=TRUE WHERE revoked=FALSE AND expires_at < %s", (now,))
                exp_tokens = cur.rowcount
                cur.execute("UPDATE org_invitations SET status='expired' WHERE status='active' AND expires_at IS NOT NULL AND expires_at < %s", (now,))
                exp_invites = cur.rowcount
                cur.execute("UPDATE org_course_assignments SET status='expired' WHERE status='active' AND end_date IS NOT NULL AND end_date <> '' AND end_date < %s", (today,))
                exp_assignments = cur.rowcount
                cur.execute("UPDATE organisations SET status='expired', updated_at=%s WHERE status='invited' AND onboarding_expires_at IS NOT NULL AND onboarding_expires_at < %s", (now, now))
                exp_orgs = cur.rowcount
            conn.commit()
        return {
            "checked_at": now,
            "expired_tokens": exp_tokens,
            "expired_invitations": exp_invites,
            "expired_assignments": exp_assignments,
            "expired_onboarding_orgs": exp_orgs,
        }


org_store = OrgStore()
