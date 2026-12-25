"""Vectors container entrypoint (multi-product semantic vector store backed by PostgreSQL)."""

from contextlib import asynccontextmanager

from fastapi import FastAPI

from Vectors.jinvexa.embedder import is_model_loaded, warm_model_background
from Vectors.jinvexa.router import router as jinvexa_vectors_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    warm_model_background()
    yield


app = FastAPI(title="Jinvexa Platform - Vectors Service", version="1.0.0", lifespan=lifespan)
app.include_router(jinvexa_vectors_router)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "vectors",
        "products": ["jinvexa"],
        "model_loaded": is_model_loaded(),
    }
