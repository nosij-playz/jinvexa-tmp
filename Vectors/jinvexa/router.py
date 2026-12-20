"""Jinvexa Vectors FastAPI router mounted at /jinvexa."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from Vectors.jinvexa.embedder import MODEL_NAME
from Vectors.jinvexa.vector_store import vector_store

router = APIRouter(prefix="/jinvexa", tags=["jinvexa-vectors"])


class IngestRequest(BaseModel):
    doc_id: str = Field(..., min_length=1)
    title: str = ""
    content: str = ""
    metadata: Dict[str, Any] = {}


class QueryRequest(BaseModel):
    doc_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)
    top_k: int = Field(default=4, ge=1, le=12)


@router.post("/ingest")
def ingest(req: IngestRequest):
    if not req.content.strip():
        raise HTTPException(status_code=400, detail="Document content is empty")
    return vector_store.ingest_document(
        doc_id=req.doc_id,
        title=req.title,
        content=req.content,
        metadata=req.metadata,
    )


@router.post("/query")
def query(req: QueryRequest):
    results = vector_store.query_document(
        doc_id=req.doc_id,
        question=req.question,
        top_k=req.top_k,
    )
    return {
        "doc_id": req.doc_id,
        "question": req.question,
        "model": MODEL_NAME,
        "results": results,
    }


@router.get("/documents/{doc_id}/status")
def doc_status(doc_id: str):
    count = vector_store.count_chunks(doc_id)
    return {"doc_id": doc_id, "indexed": count > 0, "chunks_count": count, "model": MODEL_NAME}


@router.delete("/documents/{doc_id}")
def delete_doc(doc_id: str):
    deleted = vector_store.delete_document(doc_id)
    return {"doc_id": doc_id, "deleted_chunks": deleted}
