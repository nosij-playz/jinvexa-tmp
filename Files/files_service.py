"""Generic multi-product FILES container service: persists all generated runtime files in /data."""

import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import Body, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel

DATA_ROOT = Path(os.environ.get("DATA_ROOT", "/data")).resolve()
DATA_ROOT.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD_BYTES = max(1, int(os.environ.get("MAX_UPLOAD_MB", "100"))) * 1024 * 1024

app = FastAPI(title="Platform FILES Service", version="1.0.0")


def _safe_path(product: str, category: str, filename: str = "") -> Path:
    base = (DATA_ROOT / product / category).resolve()
    if DATA_ROOT not in base.parents and base != DATA_ROOT:
        raise HTTPException(status_code=400, detail="Invalid product or category path")
    if filename:
        target = (base / filename).resolve()
        if base not in target.parents and target != base:
            raise HTTPException(status_code=400, detail="Invalid filename path")
        return target
    return base


class TextWriteRequest(BaseModel):
    filename: str
    content: str


class SqliteConvRequest(BaseModel):
    user_id: str
    session_id: Optional[str] = None
    mode: str = "session"


class SqliteMsgRequest(BaseModel):
    role: str
    content: str


@app.get("/health")
def health():
    products = [p.name for p in DATA_ROOT.iterdir() if p.is_dir()]
    return {"status": "ok", "service": "FILES", "data_root": str(DATA_ROOT), "products": products}


@app.post("/files/{product}/{category:path}/upload")
async def upload_binary(product: str, category: str, file: UploadFile = File(...), custom_name: Optional[str] = None):
    target_dir = _safe_path(product, category)
    target_dir.mkdir(parents=True, exist_ok=True)
    name = Path(custom_name or file.filename or "file.bin").name
    dest = _safe_path(product, category, name)
    total = 0
    chunk_size = 1024 * 1024
    with dest.open("wb") as handle:
        while True:
            chunk = await file.read(chunk_size)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_UPLOAD_BYTES:
                handle.close()
                if dest.exists():
                    dest.unlink()
                raise HTTPException(
                    status_code=413,
                    detail=f"Upload exceeds maximum allowed size ({MAX_UPLOAD_BYTES // (1024 * 1024)} MB)",
                )
            handle.write(chunk)
    rel = f"{product}/{category}/{name}"
    return {"path": rel, "filename": name, "size": total}


@app.post("/files/{product}/{category:path}/text")
def write_text(product: str, category: str, req: TextWriteRequest):
    dest = _safe_path(product, category, req.filename)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(req.content, encoding="utf-8")
    rel = f"{product}/{category}/{req.filename}"
    return {"path": rel, "filename": req.filename, "size": len(req.content.encode("utf-8"))}


@app.get("/files/{product}/{category}")
def list_files(product: str, category: str, suffix: Optional[str] = None):
    target_dir = _safe_path(product, category)
    if not target_dir.exists():
        return {"files": []}
    items = []
    for p in sorted(target_dir.rglob("*")):
        if p.is_file():
            if suffix and not p.name.endswith(suffix):
                continue
            items.append(str(p.relative_to(target_dir)).replace("\\", "/"))
    return {"files": items}


@app.get("/files/{product}/{category}/{filename:path}")
def read_file(product: str, category: str, filename: str):
    dest = _safe_path(product, category, filename)
    if not dest.exists() or not dest.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(dest, filename=dest.name)


@app.delete("/files/{product}/{category}/{filename:path}")
def delete_file(product: str, category: str, filename: str):
    dest = _safe_path(product, category, filename)
    if dest.exists() and dest.is_file():
        dest.unlink()
        return {"status": "deleted"}
    return {"status": "not_found"}


# ==================== MENTORING SQLITE STORAGE IN FILES ====================

def _mentoring_conn(product: str) -> sqlite3.Connection:
    db_path = _safe_path(product, "mentoring", "mentoring_memory.db")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS mentoring_conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            session_id TEXT,
            mode TEXT NOT NULL,
            created_at TEXT NOT NULL,
            last_accessed TEXT NOT NULL,
            message_count INTEGER DEFAULT 0,
            token_count INTEGER DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS mentoring_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            timestamp TEXT NOT NULL
        )
    """)
    conn.commit()
    return conn


@app.post("/sqlite/{product}/mentoring/conversations")
def create_mentoring_conv(product: str, req: SqliteConvRequest):
    now = datetime.now().isoformat()
    with _mentoring_conn(product) as conn:
        cur = conn.execute(
            """INSERT INTO mentoring_conversations
               (user_id, session_id, mode, created_at, last_accessed, message_count, token_count)
               VALUES (?, ?, ?, ?, ?, 0, 0)""",
            (req.user_id, req.session_id, req.mode, now, now),
        )
        conn.commit()
        return {"conversation_id": str(cur.lastrowid)}


@app.post("/sqlite/{product}/mentoring/conversations/{conv_id}/messages")
def add_mentoring_msg(product: str, conv_id: str, req: SqliteMsgRequest):
    now = datetime.now().isoformat()
    tokens = max(1, len(req.content) // 4)
    with _mentoring_conn(product) as conn:
        conn.execute(
            "INSERT INTO mentoring_messages (conversation_id, role, content, timestamp) VALUES (?, ?, ?, ?)",
            (int(conv_id), req.role, req.content, now),
        )
        conn.execute(
            """UPDATE mentoring_conversations
               SET last_accessed = ?, message_count = message_count + 1, token_count = token_count + ?
               WHERE id = ?""",
            (now, tokens, int(conv_id)),
        )
        conn.commit()
    return {"status": "ok"}


@app.get("/sqlite/{product}/mentoring/conversations/{conv_id}/messages")
def get_mentoring_msgs(product: str, conv_id: str, limit: int = 20):
    with _mentoring_conn(product) as conn:
        rows = conn.execute(
            """SELECT role, content, timestamp FROM mentoring_messages
               WHERE conversation_id = ? ORDER BY id DESC LIMIT ?""",
            (int(conv_id), limit),
        ).fetchall()
        msgs = [dict(r) for r in reversed(rows)]
        return {"messages": msgs}


@app.get("/sqlite/{product}/mentoring/conversations/{conv_id}")
def get_mentoring_conv(product: str, conv_id: str):
    with _mentoring_conn(product) as conn:
        row = conn.execute(
            "SELECT * FROM mentoring_conversations WHERE id = ?",
            (int(conv_id),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return {"info": dict(row)}


@app.get("/sqlite/{product}/mentoring/user/{user_id}")
def list_mentoring_convs(product: str, user_id: str):
    with _mentoring_conn(product) as conn:
        rows = conn.execute(
            "SELECT * FROM mentoring_conversations WHERE user_id = ? ORDER BY last_accessed DESC",
            (user_id,),
        ).fetchall()
        return {"conversations": [dict(r) for r in rows]}


@app.post("/sqlite/{product}/mentoring/conversations/{conv_id}/manage")
def manage_mentoring_history(product: str, conv_id: str, max_messages: int = 50):
    with _mentoring_conn(product) as conn:
        rows = conn.execute(
            "SELECT id FROM mentoring_messages WHERE conversation_id = ? ORDER BY id DESC",
            (int(conv_id),),
        ).fetchall()
        if len(rows) > max_messages:
            keep_ids = {r["id"] for r in rows[:max_messages]}
            all_ids = [r["id"] for r in rows]
            del_ids = [i for i in all_ids if i not in keep_ids]
            conn.executemany("DELETE FROM mentoring_messages WHERE id = ?", [(i,) for i in del_ids])
            conn.execute(
                "UPDATE mentoring_conversations SET message_count = ? WHERE id = ?",
                (len(keep_ids), int(conv_id)),
            )
            conn.commit()
    return {"status": "ok"}


@app.post("/sqlite/{product}/mentoring/gc")
def gc_mentoring(product: str, max_age_days: int = 7):
    cutoff = (datetime.now() - timedelta(days=max_age_days)).isoformat()
    with _mentoring_conn(product) as conn:
        old = conn.execute(
            "SELECT id FROM mentoring_conversations WHERE last_accessed < ?",
            (cutoff,),
        ).fetchall()
        for row in old:
            conn.execute("DELETE FROM mentoring_messages WHERE conversation_id = ?", (row["id"],))
            conn.execute("DELETE FROM mentoring_conversations WHERE id = ?", (row["id"],))
        conn.commit()
        return {"deleted": len(old)}
