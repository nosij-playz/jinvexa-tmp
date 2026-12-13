"""Vault-backed Ollama settings helper for Connectors/jinvexa."""

from Connectors.vault_client import vault_client

VISION_MODELS = {"gemma4:31b-cloud", "minimax-m3:cloud"}


def get_ollama_settings() -> tuple[str, str]:
    cfg = vault_client.get_secret("jinvexa/ollama")
    host = cfg.get("OLLAMA_HOST", "http://host.docker.internal:11434")
    model = cfg.get("MODEL") or cfg.get("OLLAMA_MODEL") or "gemma4:31b-cloud"
    return host, model


def supports_vision(model_name: str) -> bool:
    return model_name in VISION_MODELS
