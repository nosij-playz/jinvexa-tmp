"""YAML-backed model configuration merged with HashiCorp Vault secrets."""

from pathlib import Path
from typing import Dict, List, Optional

import yaml

from Agents.vault_client import vault_client

CONFIG_YAML_PATH = Path(__file__).resolve().parent / "config.yaml"


class Config:
    """Loads model catalog from config.yaml and active credentials/model from Vault."""

    VAULT_OLLAMA_PATH = "jinvexa/ollama"

    def __init__(self, config_path: Optional[Path] = None):
        path = config_path or CONFIG_YAML_PATH
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        self.AVAILABLE_MODELS: Dict[str, Dict] = raw.get("models", {})
        self.VISION_MODELS: List[str] = raw.get("vision_models", [])
        default_model = raw.get("default_model", "gemma4:31b-cloud")
        default_host = raw.get("default_ollama_host", "http://host.docker.internal:11434")

        ollama_cfg = vault_client.get_secret(self.VAULT_OLLAMA_PATH)
        self.ollama_host = ollama_cfg.get("OLLAMA_HOST", default_host)
        self.model = ollama_cfg.get("MODEL") or ollama_cfg.get("OLLAMA_MODEL") or default_model

        if self.AVAILABLE_MODELS and self.model not in self.AVAILABLE_MODELS:
            first_model = next(iter(self.AVAILABLE_MODELS))
            print(f"⚠️ Model '{self.model}' not in config.yaml. Using '{first_model}'")
            self.model = first_model

    def get_model(self) -> str:
        return self.model

    def get_ollama_host(self) -> str:
        ollama_cfg = vault_client.get_secret(self.VAULT_OLLAMA_PATH)
        if ollama_cfg.get("OLLAMA_HOST"):
            self.ollama_host = ollama_cfg["OLLAMA_HOST"]
        return self.ollama_host

    def set_model(self, model_name: str) -> bool:
        if model_name in self.AVAILABLE_MODELS:
            self.model = model_name
            existing = vault_client.get_secret(self.VAULT_OLLAMA_PATH, cache_ttl=0)
            existing["MODEL"] = model_name
            existing["OLLAMA_MODEL"] = model_name
            existing.setdefault("OLLAMA_HOST", self.ollama_host)
            vault_client.put_secret(self.VAULT_OLLAMA_PATH, existing)
            return True
        return False

    def get_available_models(self) -> List[tuple]:
        return [(k, v.get("description", "")) for k, v in self.AVAILABLE_MODELS.items()]

    def get_model_description(self, model_name: str) -> Optional[str]:
        return self.AVAILABLE_MODELS.get(model_name, {}).get("description")

    def get_model_capabilities(self, model_name: str) -> List[str]:
        return self.AVAILABLE_MODELS.get(model_name, {}).get("capabilities", ["text"])

    def get_model_type(self, model_name: str) -> str:
        return self.AVAILABLE_MODELS.get(model_name, {}).get("type", "text")

    def supports_document_scan(self, model_name: Optional[str] = None) -> bool:
        return (model_name or self.model) in self.VISION_MODELS

    def get_vision_models(self) -> List[str]:
        return list(self.VISION_MODELS)

    def get_text_models(self) -> List[str]:
        return [m for m in self.AVAILABLE_MODELS if m not in self.VISION_MODELS]
