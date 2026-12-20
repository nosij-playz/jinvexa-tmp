"""PostgreSQL store for Platform Admin curated courses and Airflow DAG run logs."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from Connectors.jinvexa.db_config import postgres_db

logger = logging.getLogger("Connectors.jinvexa.curated_store")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_curated(row: Any) -> Dict[str, Any]:
    if isinstance(row, dict):
        d = dict(row)
        return {
            "id": d["id"],
            "title": d["title"],
            "description": d.get("description") or "",
            "category": d.get("category") or "General",
            "theme_suggestion": d.get("theme_suggestion") or "topic focused",
            "start_date": d.get("start_date"),
            "expiry_date": d.get("expiry_date"),
            "document_path": d.get("document_path"),
            "document_filename": d.get("document_filename"),
            "document_content": d.get("document_content") or "",
            "status": d.get("status") or "pending_review",
            "is_expired": bool(d.get("is_expired")),
            "doc_quality_status": d.get("doc_quality_status") or "pending",
            "doc_quality_score": d.get("doc_quality_score"),
            "doc_quality_report": d.get("doc_quality_report"),
            "course_quality_status": d.get("course_quality_status") or "pending",
            "course_quality_score": d.get("course_quality_score"),
            "course_quality_report": d.get("course_quality_report"),
            "session_id": d.get("session_id"),
            "created_by": d.get("created_by"),
            "created_at": d.get("created_at"),
            "updated_at": d.get("updated_at"),
            "archived_at": d.get("archived_at"),
            "status_before_archive": d.get("status_before_archive"),
        }
    (
        cid,
        title,
        description,
        theme_suggestion,
        start_date,
        expiry_date,
        document_path,
        document_filename,
        document_content,
        status,
        is_expired,
        doc_quality_status,
        doc_quality_score,
        doc_quality_report,
        course_quality_status,
        course_quality_score,
        course_quality_report,
        session_id,
        created_by,
        created_at,
        updated_at,
        archived_at,
        status_before_archive,
    ) = row
    return {
        "id": cid,
        "title": title,
        "description": description or "",
        "theme_suggestion": theme_suggestion or "topic focused",
        "start_date": start_date,
        "expiry_date": expiry_date,
        "document_path": document_path,
        "document_filename": document_filename,
        "document_content": document_content or "",
        "status": status,
        "is_expired": bool(is_expired),
        "doc_quality_status": doc_quality_status,
        "doc_quality_score": doc_quality_score,
        "doc_quality_report": doc_quality_report,
        "course_quality_status": course_quality_status,
        "course_quality_score": course_quality_score,
        "course_quality_report": course_quality_report,
        "session_id": session_id,
        "created_by": created_by,
        "created_at": created_at,
        "updated_at": updated_at,
        "archived_at": archived_at,
        "status_before_archive": status_before_archive,
    }


class CuratedStore:
    def __init__(self) -> None:
        self._initialized = False

    def ensure_tables(self) -> None:
        if self._initialized:
            return
        ddl = """
        CREATE TABLE IF NOT EXISTS curated_courses (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT 'General',
            theme_suggestion TEXT NOT NULL DEFAULT 'topic focused',
            start_date TEXT,
            expiry_date TEXT,
            document_path TEXT,
            document_filename TEXT,
            document_content TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending_review',
            is_expired BOOLEAN NOT NULL DEFAULT FALSE,
            doc_quality_status TEXT NOT NULL DEFAULT 'pending',
            doc_quality_score INTEGER,
            doc_quality_report JSONB,
            course_quality_status TEXT NOT NULL DEFAULT 'pending',
            course_quality_score INTEGER,
            course_quality_report JSONB,
            session_id TEXT,
            created_by TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            archived_at TEXT,
            status_before_archive TEXT
        );
        ALTER TABLE curated_courses ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT 'General';
        ALTER TABLE curated_courses ADD COLUMN IF NOT EXISTS archived_at TEXT;
        ALTER TABLE curated_courses ADD COLUMN IF NOT EXISTS status_before_archive TEXT;
        CREATE INDEX IF NOT EXISTS idx_curated_status ON curated_courses(status);
        CREATE INDEX IF NOT EXISTS idx_curated_category ON curated_courses(category);
        CREATE INDEX IF NOT EXISTS idx_curated_expiry ON curated_courses(expiry_date);

        CREATE TABLE IF NOT EXISTS dag_runs (
            id TEXT PRIMARY KEY,
            dag_id TEXT NOT NULL,
            dag_run_id TEXT NOT NULL,
            target_type TEXT NOT NULL DEFAULT 'batch',
            target_id TEXT NOT NULL DEFAULT '',
            state TEXT NOT NULL DEFAULT 'success',
            result_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
            triggered_by TEXT NOT NULL DEFAULT 'airflow',
            started_at TEXT NOT NULL,
            finished_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_dag_runs_dag_id ON dag_runs(dag_id);
        CREATE INDEX IF NOT EXISTS idx_dag_runs_started_at ON dag_runs(started_at DESC);
        """
        try:
            with postgres_db.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(ddl)
                conn.commit()
            self._initialized = True
        except Exception as exc:
            logger.warning("Failed to ensure curated/dag_runs tables: %s", exc)
            raise

    def list_curated(self, include_content: bool = False, include_archived: bool = False) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, title, description, category, theme_suggestion, start_date, expiry_date,
                           document_path, document_filename, document_content, status, is_expired,
                           doc_quality_status, doc_quality_score, doc_quality_report,
                           course_quality_status, course_quality_score, course_quality_report,
                           session_id, created_by, created_at, updated_at, archived_at, status_before_archive
                    FROM curated_courses
                    WHERE (%s OR archived_at IS NULL)
                    ORDER BY created_at DESC
                    """,
                    (include_archived,),
                )
                rows = cur.fetchall()
        items = [_row_to_curated(r) for r in rows]
        if not include_content:
            for item in items:
                content = item.get("document_content") or ""
                item["document_chars"] = len(content)
                item["document_content"] = content[:500]
        return items

    def get_curated(self, curated_id: str) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, title, description, category, theme_suggestion, start_date, expiry_date,
                           document_path, document_filename, document_content, status, is_expired,
                           doc_quality_status, doc_quality_score, doc_quality_report,
                           course_quality_status, course_quality_score, course_quality_report,
                           session_id, created_by, created_at, updated_at, archived_at, status_before_archive
                    FROM curated_courses
                    WHERE id = %s
                    """,
                    (curated_id,),
                )
                row = cur.fetchone()
        return _row_to_curated(row) if row else None

    def create_curated(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.ensure_tables()
        cid = payload.get("id") or f"curated_{uuid.uuid4().hex[:12]}"
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO curated_courses (
                        id, title, description, category, theme_suggestion, start_date, expiry_date,
                        document_path, document_filename, document_content, status, is_expired,
                        doc_quality_status, course_quality_status, session_id, created_by,
                        created_at, updated_at
                    ) VALUES (
                        %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s,
                        %s, %s, %s, %s,
                        %s, %s
                    )
                    """,
                    (
                        cid,
                        payload["title"],
                        payload.get("description", ""),
                        payload.get("category") or "General",
                        payload.get("theme_suggestion", "topic focused"),
                        payload.get("start_date"),
                        payload.get("expiry_date"),
                        payload.get("document_path"),
                        payload.get("document_filename"),
                        payload.get("document_content", ""),
                        payload.get("status", "pending_review"),
                        bool(payload.get("is_expired", False)),
                        payload.get("doc_quality_status", "pending"),
                        payload.get("course_quality_status", "pending"),
                        payload.get("session_id"),
                        str(payload.get("created_by") or "admin"),
                        now,
                        now,
                    ),
                )
            conn.commit()
        return self.get_curated(cid) or {"id": cid}

    def update_curated(self, curated_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        self.ensure_tables()
        allowed = {
            "title",
            "description",
            "category",
            "theme_suggestion",
            "start_date",
            "expiry_date",
            "document_path",
            "document_filename",
            "document_content",
            "status",
            "is_expired",
            "doc_quality_status",
            "doc_quality_score",
            "doc_quality_report",
            "course_quality_status",
            "course_quality_score",
            "course_quality_report",
            "session_id",
        }
        sets = []
        values: List[Any] = []
        for k, v in patch.items():
            if k not in allowed:
                continue
            if k in ("doc_quality_report", "course_quality_report"):
                sets.append(f"{k} = %s::jsonb")
                values.append(json.dumps(v) if v is not None else None)
            else:
                sets.append(f"{k} = %s")
                values.append(v)
        if not sets:
            return self.get_curated(curated_id)
        sets.append("updated_at = %s")
        values.append(_now_iso())
        values.append(curated_id)
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"UPDATE curated_courses SET {', '.join(sets)} WHERE id = %s",
                    tuple(values),
                )
            conn.commit()
        return self.get_curated(curated_id)

    def archive_curated(self, curated_id: str) -> bool:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE curated_courses SET status_before_archive=status, status='archived', archived_at=%s, updated_at=%s WHERE id=%s AND archived_at IS NULL",
                    (_now_iso(), _now_iso(), curated_id),
                )
                deleted = cur.rowcount > 0
            conn.commit()
        return deleted

    def restore_curated(self, curated_id: str) -> bool:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE curated_courses SET status=COALESCE(status_before_archive, 'pending_review'), status_before_archive=NULL, archived_at=NULL, updated_at=%s WHERE id=%s AND archived_at IS NOT NULL",
                    (_now_iso(), curated_id),
                )
                restored = cur.rowcount > 0
            conn.commit()
        return restored

    def expire_overdue_curated(self, as_of_date: Optional[str] = None) -> Dict[str, Any]:
        """Mark expired curated docs as rejected and flag all respective generated courses as expired."""
        self.ensure_tables()
        today_str = as_of_date or date.today().isoformat()
        now = _now_iso()
        expired_ids: List[str] = []
        affected_sessions: List[str] = []

        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, title, expiry_date, session_id, doc_quality_report
                    FROM curated_courses
                    WHERE expiry_date IS NOT NULL
                      AND expiry_date <> ''
                      AND expiry_date < %s
                    """,
                    (today_str,),
                )
                overdue_rows = cur.fetchall()

                for row in overdue_rows:
                    cid = row["id"] if isinstance(row, dict) else row[0]
                    title = row["title"] if isinstance(row, dict) else row[1]
                    expiry_date = row["expiry_date"] if isinstance(row, dict) else row[2]
                    session_id = row["session_id"] if isinstance(row, dict) else row[3]
                    report = row["doc_quality_report"] if isinstance(row, dict) else row[4]
                    expired_ids.append(cid)
                    rep = report if isinstance(report, dict) else {}
                    rep["expiry_status"] = "expired"
                    rep["expired_on"] = expiry_date
                    rep["expired_checked_at"] = now
                    rep["expiry_reason"] = f"Curated document '{title}' expired on {expiry_date}."
                    cur.execute(
                        """
                        UPDATE curated_courses
                        SET is_expired = TRUE,
                            status = 'rejected',
                            doc_quality_status = 'rejected',
                            doc_quality_report = %s::jsonb,
                            updated_at = %s
                        WHERE id = %s
                        """,
                        (json.dumps(rep), now, cid),
                    )

                    # Mark the linked generated session AND any session referencing this curated_id
                    if session_id:
                        cur.execute("SELECT session_id, data FROM sessions WHERE session_id = %s", (session_id,))
                        srows = cur.fetchall()
                    else:
                        srows = []
                    cur.execute(
                        "SELECT session_id, data FROM sessions WHERE data->'metadata'->>'curated_id' = %s",
                        (cid,),
                    )
                    by_meta = cur.fetchall()

                    seen_sids = set()
                    for srow in list(srows) + list(by_meta):
                        sid = srow["session_id"] if isinstance(srow, dict) else srow[0]
                        sdata = srow["data"] if isinstance(srow, dict) else srow[1]
                        if sid in seen_sids:
                            continue
                        seen_sids.add(sid)
                        d = sdata if isinstance(sdata, dict) else {}
                        meta = d.get("metadata") if isinstance(d.get("metadata"), dict) else {}
                        meta["is_expired"] = True
                        meta["course_status"] = "expired"
                        meta["expired_date"] = expiry_date
                        meta["curated_id"] = cid
                        d["metadata"] = meta
                        cur.execute(
                            "UPDATE sessions SET data = %s::jsonb, last_accessed = %s WHERE session_id = %s",
                            (json.dumps(d), now, sid),
                        )
                        affected_sessions.append(sid)
            conn.commit()

        return {
            "checked_as_of": today_str,
            "expired_curated_count": len(expired_ids),
            "expired_curated_ids": expired_ids,
            "affected_session_count": len(affected_sessions),
            "affected_sessions": affected_sessions,
        }

    def log_dag_run(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        self.ensure_tables()
        rid = payload.get("id") or f"run_{uuid.uuid4().hex[:12]}"
        now = _now_iso()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO dag_runs (
                        id, dag_id, dag_run_id, target_type, target_id,
                        state, result_summary, triggered_by, started_at, finished_at
                    ) VALUES (
                        %s, %s, %s, %s, %s,
                        %s, %s::jsonb, %s, %s, %s
                    )
                    """,
                    (
                        rid,
                        payload.get("dag_id", "unknown"),
                        payload.get("dag_run_id", rid),
                        payload.get("target_type", "batch"),
                        str(payload.get("target_id", "")),
                        payload.get("state", "success"),
                        json.dumps(payload.get("result_summary") or {}),
                        payload.get("triggered_by", "airflow"),
                        payload.get("started_at") or now,
                        payload.get("finished_at") or now,
                    ),
                )
            conn.commit()
        return {"id": rid, **payload}

    def list_dag_runs(self, dag_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        self.ensure_tables()
        with postgres_db.connection() as conn:
            with conn.cursor() as cur:
                if dag_id:
                    cur.execute(
                        """
                        SELECT id, dag_id, dag_run_id, target_type, target_id,
                               state, result_summary, triggered_by, started_at, finished_at
                        FROM dag_runs
                        WHERE dag_id = %s
                        ORDER BY started_at DESC
                        LIMIT %s
                        """,
                        (dag_id, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, dag_id, dag_run_id, target_type, target_id,
                               state, result_summary, triggered_by, started_at, finished_at
                        FROM dag_runs
                        ORDER BY started_at DESC
                        LIMIT %s
                        """,
                        (limit,),
                    )
                rows = cur.fetchall()
        return [
            {
                "id": r["id"] if isinstance(r, dict) else r[0],
                "dag_id": r["dag_id"] if isinstance(r, dict) else r[1],
                "dag_run_id": r["dag_run_id"] if isinstance(r, dict) else r[2],
                "target_type": r["target_type"] if isinstance(r, dict) else r[3],
                "target_id": r["target_id"] if isinstance(r, dict) else r[4],
                "state": r["state"] if isinstance(r, dict) else r[5],
                "result_summary": (r["result_summary"] if isinstance(r, dict) else r[6]) or {},
                "triggered_by": r["triggered_by"] if isinstance(r, dict) else r[7],
                "started_at": r["started_at"] if isinstance(r, dict) else r[8],
                "finished_at": r["finished_at"] if isinstance(r, dict) else r[9],
            }
            for r in rows
        ]


curated_store = CuratedStore()
