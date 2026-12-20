"""Vectors container entrypoint (multi-product semantic vector store backed by PostgreSQL)."""

from fastapi import FastAPI

from Vectors.jinvexa.router import router as jinvexa_vectors_router

app = FastAPI(title="Jinvexa Platform - Vectors Service", version="1.0.0")
app.include_router(jinvexa_vectors_router)


@app.get("/health")
def health():
    return {"status": "ok", "service": "vectors", "products": ["jinvexa"]}
