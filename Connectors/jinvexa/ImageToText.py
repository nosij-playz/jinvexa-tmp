# D:\Jinvexa\DataHandle\Utils\ImageToText.py

import os
from typing import Optional, Any

try:
    import ollama
except Exception:
    ollama = None

from Connectors.jinvexa.ollama_config import get_ollama_settings, supports_vision


class ImageToText:
    """
    Image to Text extraction using Ollama vision models.
    """

    def __init__(self, llm_client: Optional[Any] = None, model: Optional[str] = None):
        """
        Initialize ImageToText with either an LLM client or a model name.
        """
        self.llm_client = llm_client
        self.ollama_host, default_model = get_ollama_settings()

        if self.llm_client and getattr(self.llm_client, "model", None):
            self.model = self.llm_client.model
        elif model:
            self.model = model
        else:
            self.model = default_model

        if not supports_vision(self.model):
            print(f"⚠️ Warning: Model '{self.model}' does not support document scanning/OCR.")

    def extract(self, path: str) -> str:
        """
        Extract text from an image using Ollama vision model.
        """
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

        if ollama is None:
            print("❌ Ollama library not available in this environment.")
            return "NO_TEXT_FOUND"

        try:
            host, _ = get_ollama_settings()
            client = ollama.Client(host=host)
            response = client.chat(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are an OCR engine.\n"
                            "Extract every visible piece of text exactly as written.\n"
                            "Do not summarize.\n"
                            "Do not explain.\n"
                            "Do not translate.\n"
                            "Do not correct spelling or grammar.\n"
                            "Preserve line breaks, headings, tables, bullet points, and spacing as closely as possible.\n"
                            "If no text is present, return exactly: NO_TEXT_FOUND"
                        ),
                    },
                    {
                        "role": "user",
                        "content": "Extract all text from this image.",
                        "images": [path],
                    },
                ],
            )
            return response["message"]["content"].strip()
        except Exception as e:
            print(f"❌ Image extraction error: {e}")
            return "NO_TEXT_FOUND"
