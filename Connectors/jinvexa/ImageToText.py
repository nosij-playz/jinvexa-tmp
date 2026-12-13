"""Image to Text extraction using NVIDIA NIM Vision (primary) + Groq (backup)."""

import os
from typing import Optional, Any

from Connectors.jinvexa.llm_client import extract_image_text, get_llm_settings, supports_vision


class ImageToText:
    """Image to Text extraction using OpenAI-compatible Vision models."""

    def __init__(self, llm_client: Optional[Any] = None, model: Optional[str] = None):
        self.llm_client = llm_client
        settings = get_llm_settings()
        self.model = model or settings["vision_model"]

    def extract(self, path: str) -> str:
        if not os.path.exists(path):
            raise FileNotFoundError(f"Image not found: {path}")

        ext = os.path.splitext(path)[1].lower()
        supported = [".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"]
        if ext not in supported:
            raise ValueError(f"Unsupported image format: {ext}")

        if not supports_vision(self.model):
            return f"NO_TEXT_FOUND - Model {self.model} doesn't support OCR"

        if self.llm_client and hasattr(self.llm_client, "extract_text_from_image"):
            return self.llm_client.extract_text_from_image(path)

        return extract_image_text(
            path,
            system_prompt=(
                "You are an OCR engine.\n"
                "Extract every visible piece of text exactly as written.\n"
                "Do not summarize.\n"
                "Do not explain.\n"
                "Do not translate.\n"
                "Do not correct spelling or grammar.\n"
                "Preserve line breaks, headings, tables, bullet points, and spacing as closely as possible.\n"
                "If no text is present, return exactly: NO_TEXT_FOUND"
            ),
            user_prompt="Extract all text from this image.",
        )
