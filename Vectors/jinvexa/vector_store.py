"""PostgreSQL-backed vector chunk store for curated documents (works for ALL statuses)."""

from __future__ import annotations

import json
import logging
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Generator, List

import psycopg2
from psycopg2.extras import RealDictCursor

from Vectors.jinvexa.embedder import MODEL_NAME, chunk_text, cosine_similarity, embed_texts
from Vectors.vault_client import vault_client

logger = logging.getLogger("Vectors.jinvexa.store")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class VectorStore:
    def __init__(self) -> None:
        self._initialized = False

    def _pg_config(self) -> Dict[str, Any]:
        sec = vault_client.get_secret("jinvexa/postgres")
        return {
            "host": sec.get("DB_HOST") or os.environ.get("DB_HOST") or "db",
            "port": int(sec.get("DB_PORT") or os.environ.get("DB_PORT") or 5432),
            "dbname": sec.get("DB_NAME") or os.environ.get("DB_NAME") or "jinvexa",
            "user": sec.get("DB_USER") or os.environ.get("DB_USER") or "jinvexa",
            "password": sec.get("DB_PASSWORD") or os.environ.get("DB_PASSWORD") or "",
        }

    @contextmanager
    def connection(self) -> Generator[Any, None, None]:
        cfg = self._pg_config()
        conn = psycopg2.connect(**cfg, cursor_factory=RealDictCursor)
        try:
            yield conn
        finally:
            conn.close()

    def ensure_tables(self) -> None:
        if self._initialized:
            return
        ddl = """
        CREATE TABLE IF NOT EXISTS doc_chunks (
            id SERIAL PRIMARY KEY,
            doc_id TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            chunk_index INTEGER NOT NULL,
            chunk_text TEXT NOT NULL,
            embedding DOUBLE PRECISION[] NOT NULL,
            metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
            org_id TEXT,
            doc_version INTEGER NOT NULL DEFAULT 1,
            course_type TEXT,
            audience_type TEXT,
            created_at TEXT NOT NULL
        );
        ALTER TABLE doc_chunks ADD COLUMN IF NOT EXISTS org_id TEXT;
        ALTER TABLE doc_chunks ADD COLUMN IF NOT EXISTS doc_version INTEGER NOT NULL DEFAULT 1;
        ALTER TABLE doc_chunks ADD COLUMN IF NOT EXISTS course_type TEXT;
        ALTER TABLE doc_chunks ADD COLUMN IF NOT EXISTS audience_type TEXT;
        CREATE INDEX IF NOT EXISTS idx_doc_chunks_doc_id ON doc_chunks(doc_id);
        CREATE INDEX IF NOT EXISTS idx_doc_chunks_org_id ON doc_chunks(org_id);
        """
        last_err = None
        for _ in range(10):
            try:
                with self.connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(ddl)
                    conn.commit()
                self._initialized = True
                return
            except Exception as exc:
                last_err = exc
                time.sleep(2)
        raise RuntimeError(f"Vectors could not initialize Postgres table: {last_err}")

    def ingest_document(
        self,
        doc_id: str,
        title: str,
        content: str,
        metadata: Dict[str, Any] | None = None,
        org_id: str | None = None,
        doc_version: int = 1,
        course_type: str | None = None,
        audience_type: str | None = None,
    ) -> Dict[str, Any]:
        self.ensure_tables()
        chunks = chunk_text(content)
        if not chunks:
            return {"doc_id": doc_id, "chunks_indexed": 0, "model": MODEL_NAME, "org_id": org_id}

        embeddings = embed_texts(chunks)
        now = _now_iso()
        meta_json = json.dumps(metadata or {})

        with self.connection() as conn:
            with conn.cursor() as cur:
                if org_id:
                    cur.execute("DELETE FROM doc_chunks WHERE doc_id = %s AND org_id = %s", (doc_id, org_id))
                else:
                    cur.execute("DELETE FROM doc_chunks WHERE doc_id = %s AND org_id IS NULL", (doc_id,))
                for idx, (ctext, emb) in enumerate(zip(chunks, embeddings)):
                    cur.execute(
                        """
                        INSERT INTO doc_chunks (
                            doc_id, title, chunk_index, chunk_text, embedding, metadata,
                            org_id, doc_version, course_type, audience_type, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s)
                        """,
                        (doc_id, title, idx, ctext, emb, meta_json, org_id, doc_version, course_type, audience_type, now),
                    )
            conn.commit()

        return {
            "doc_id": doc_id,
            "org_id": org_id,
            "title": title,
            "chunks_indexed": len(chunks),
            "embedding_dim": len(embeddings[0]) if embeddings else 0,
            "model": MODEL_NAME,
        }

    def query_document(
        self,
        doc_id: str | None,
        question: str,
        top_k: int = 4,
        org_id: str | None = None,
        doc_ids: List[str] | None = None,
        course_type: str | None = None,
        audience_type: str | None = None,
    ) -> List[Dict[str, Any]]:
        self.ensure_tables()
        q_emb = embed_texts([question])[0]
        clauses: List[str] = []
        params: List[Any] = []

        # Strict tenant isolation: org queries ONLY match org_id; personal queries ONLY match org_id IS NULL
        if org_id:
            clauses.append("org_id = %s")
            params.append(org_id)
        else:
            clauses.append("org_id IS NULL")

        if doc_id:
            clauses.append("doc_id = %s")
            params.append(doc_id)
        elif doc_ids:
            clauses.append("doc_id = ANY(%s)")
            params.append(doc_ids)

        if course_type:
            clauses.append("course_type = %s")
            params.append(course_type)
        if audience_type:
            clauses.append("audience_type = %s")
            params.append(audience_type)

        where_sql = " AND ".join(clauses)
        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""
                    SELECT doc_id, title, chunk_index, chunk_text, embedding, metadata,
                           org_id, doc_version, course_type, audience_type
                    FROM doc_chunks
                    WHERE {where_sql}
                    ORDER BY doc_id ASC, chunk_index ASC
                    """,
                    tuple(params),
                )
                rows = cur.fetchall()

        scored: List[Dict[str, Any]] = []
        for r in rows:
            score = cosine_similarity(q_emb, r["embedding"])
            scored.append(
                {
                    "doc_id": r["doc_id"],
                    "org_id": r["org_id"],
                    "title": r["title"],
                    "doc_version": r["doc_version"],
                    "chunk_index": r["chunk_index"],
                    "text": r["chunk_text"],
                    "score": round(score, 4),
                    "metadata": r["metadata"] or {},
                }
            )
        scored.sort(key=lambda x: x["score"], reverse=True)
        return scored[: max(1, top_k)]

    def count_chunks(self, doc_id: str) -> int:
        self.ensure_tables()
        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS cnt FROM doc_chunks WHERE doc_id = %s", (doc_id,))
                row = cur.fetchone()
        return int(row["cnt"] if row else 0)

    def delete_document(self, doc_id: str) -> int:
        self.ensure_tables()
        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM doc_chunks WHERE doc_id = %s", (doc_id,))
                deleted = cur.rowcount
            conn.commit()
        return int(deleted)


vector_store = VectorStore()
