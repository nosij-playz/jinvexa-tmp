"""Vault-backed Vision / OCR client for Connectors/jinvexa using NVIDIA NIM (primary) + Groq (backup)."""

import base64
import mimetypes
from pathlib import Path
from typing import Dict

import requests

from Connectors.vault_client import vault_client

VISION_MODELS = {"nvidia/nemotron-3.5-super-vl-120b-a12b"}


def get_llm_settings() -> Dict[str, str]:
    cfg = vault_client.get_secret("jinvexa/llm")
    return {
        "primary_provider": cfg.get("PRIMARY_PROVIDER", "nvidia"),
        "nvidia_base_url": cfg.get("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1").rstrip("/"),
        "nvidia_api_key": cfg.get("NVIDIA_API_KEY", ""),
        "groq_base_url": cfg.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/"),
        "groq_api_key": cfg.get("GROQ_API_KEY", ""),
        "model": cfg.get("MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b"),
        "vision_model": cfg.get("VISION_MODEL", "nvidia/nemotron-3.5-super-vl-120b-a12b"),
    }


def supports_vision(model_name: str) -> bool:
    return model_name in VISION_MODELS or "vision" in model_name.lower()


def extract_image_text(image_path: str, system_prompt: str, user_prompt: str) -> str:
    """Call OpenAI-compatible Vision endpoint (NVIDIA NIM primary, Groq backup) using Vault API keys."""
    settings = get_llm_settings()
    mime, _ = mimetypes.guess_type(image_path)
    mime = mime or "image/png"
    b64 = base64.b64encode(Path(image_path).read_bytes()).decode("ascii")
    data_uri = f"data:{mime};base64,{b64}"

    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": user_prompt},
                {"type": "image_url", "image_url": {"url": data_uri}},
            ],
        },
    ]

    attempts = [
        (settings["nvidia_base_url"], settings["nvidia_api_key"], settings["vision_model"]),
        (settings["groq_base_url"], settings["groq_api_key"], settings["vision_model"]),
    ]

    for base_url, api_key, model in attempts:
        if not api_key or not base_url:
            continue
        try:
            resp = requests.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"model": model, "messages": messages, "max_tokens": 2000, "temperature": 0.1},
                timeout=60,
            )
            if resp.status_code < 400:
                return resp.json()["choices"][0]["message"]["content"].strip()
        except Exception:
            continue
    return "NO_TEXT_FOUND"
