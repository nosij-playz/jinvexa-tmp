"""Free local semantic embeddings (BAAI/bge-small-en-v1.5 via fastembed ONNX) + chunking."""

from __future__ import annotations

import logging
import os
import re
import threading
from typing import List

import numpy as np

logger = logging.getLogger("Vectors.jinvexa.embedder")

MODEL_NAME = "BAAI/bge-small-en-v1.5"
CACHE_DIR = os.getenv("FASTEMBED_CACHE_PATH", "/root/.cache/fastembed")
_model_lock = threading.Lock()
_embed_model = None


def is_model_loaded() -> bool:
    return _embed_model is not None


def get_model():
    global _embed_model
    if _embed_model is None:
        with _model_lock:
            if _embed_model is None:
                from fastembed import TextEmbedding

                os.makedirs(CACHE_DIR, exist_ok=True)
                logger.info("Loading free embedding model: %s (cache=%s)", MODEL_NAME, CACHE_DIR)
                _embed_model = TextEmbedding(model_name=MODEL_NAME, cache_dir=CACHE_DIR)
    return _embed_model


def warm_model_background() -> None:
    """Pre-load the embedding model in a daemon thread so the first query does not time out."""
    def _runner():
        try:
            get_model()
            logger.info("Embedding model warmed and ready: %s", MODEL_NAME)
        except Exception as exc:
            logger.warning("Background model warm-up failed (will retry on first request): %s", exc)

    threading.Thread(target=_runner, name="vectors-model-warmup", daemon=True).start()


def chunk_text(text: str, chunk_size: int = 500, overlap: int = 80) -> List[str]:
    """Split a document into overlapping semantic chunks preserving headings/paragraphs."""
    clean = (text or "").strip()
    if not clean:
        return []

    paragraphs = [p.strip() for p in re.split(r"\n{2,}", clean) if p.strip()]
    chunks: List[str] = []
    current = ""

    for para in paragraphs:
        if len(para) > chunk_size:
            if current:
                chunks.append(current.strip())
                current = ""
            step = max(1, chunk_size - overlap)
            for i in range(0, len(para), step):
                part = para[i : i + chunk_size].strip()
                if part:
                    chunks.append(part)
        elif len(current) + len(para) + 2 <= chunk_size:
            current = f"{current}\n\n{para}".strip() if current else para
        else:
            if current:
                chunks.append(current.strip())
            tail = current[-overlap:] if overlap and len(current) > overlap else ""
            current = f"{tail} {para}".strip() if tail else para

    if current.strip():
        chunks.append(current.strip())
    return chunks


def embed_texts(texts: List[str]) -> List[List[float]]:
    if not texts:
        return []
    model = get_model()
    vectors = list(model.embed(texts))
    return [v.astype(float).tolist() for v in vectors]


def cosine_similarity(vec_a: List[float], vec_b: List[float]) -> float:
    a = np.asarray(vec_a, dtype=np.float32)
    b = np.asarray(vec_b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom == 0.0:
        return 0.0
    return float(np.dot(a, b) / denom)
