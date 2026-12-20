"""YAML-backed LLM provider & model configuration merged with HashiCorp Vault secrets."""

from pathlib import Path
from typing import Dict, List, Optional

import yaml

from Agents.vault_client import vault_client

CONFIG_YAML_PATH = Path(__file__).resolve().parent / "config.yaml"


class Config:
    """Loads provider/model catalog from config.yaml and reads API keys/overrides from Vault."""

    VAULT_LLM_PATH = "jinvexa/llm"

    def __init__(self, config_path: Optional[Path] = None):
        path = config_path or CONFIG_YAML_PATH
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        self.PROVIDERS: Dict[str, Dict] = raw.get("providers", {})
        self.AVAILABLE_MODELS: Dict[str, Dict] = raw.get("models", {})
        self.VISION_MODELS: List[str] = raw.get("vision_models", [])
        self.ROUTING: Dict = raw.get("routing", {})

        self.default_provider = raw.get("default_provider", "nvidia")
        self.backup_provider = raw.get("backup_provider", "groq")
        self.default_model = raw.get("default_model", "nvidia/nemotron-3.5-lightning-30b-a3b")
        self.default_vision_model = raw.get("default_vision_model", "nvidia/nemotron-3.5-super-vl-120b-a12b")
        self.default_backup_model = raw.get("default_backup_model", "openai/gpt-oss-20b")

        llm_cfg = vault_client.get_secret(self.VAULT_LLM_PATH)
        self.model = llm_cfg.get("MODEL") or self.default_model
        self.vision_model = llm_cfg.get("VISION_MODEL") or self.default_vision_model
        self.backup_model = llm_cfg.get("BACKUP_MODEL") or self.default_backup_model

        if self.AVAILABLE_MODELS and self.model not in self.AVAILABLE_MODELS:
            self.model = self.default_model

    def get_model(self) -> str:
        return self.model

    def get_vision_model(self) -> str:
        return self.vision_model

    def get_backup_model(self) -> str:
        return self.backup_model

    def get_provider_credentials(self, provider: str) -> Dict[str, str]:
        p_meta = self.PROVIDERS.get(provider, {})
        llm_cfg = vault_client.get_secret(self.VAULT_LLM_PATH)
        key_field = p_meta.get("api_key_vault_field", f"{provider.upper()}_API_KEY")
        url_field = f"{provider.upper()}_BASE_URL"
        return {
            "provider": provider,
            "name": p_meta.get("name", provider),
            "base_url": (llm_cfg.get(url_field) or p_meta.get("base_url", "")).rstrip("/"),
            "api_key": llm_cfg.get(key_field, ""),
        }

    def get_active_provider(self, model_name: Optional[str] = None) -> str:
        target = model_name or self.model
        return self.AVAILABLE_MODELS.get(target, {}).get("provider", self.default_provider)

    def set_model(self, model_name: str) -> bool:
        if model_name in self.AVAILABLE_MODELS:
            self.model = model_name
            existing = vault_client.get_secret(self.VAULT_LLM_PATH, cache_ttl=0)
            existing["MODEL"] = model_name
            existing.setdefault("PRIMARY_PROVIDER", self.get_active_provider(model_name))
            existing.setdefault("BACKUP_PROVIDER", self.backup_provider)
            existing.setdefault("BACKUP_MODEL", self.backup_model)
            existing.setdefault("VISION_MODEL", self.vision_model)
            existing.setdefault("NVIDIA_BASE_URL", "https://integrate.api.nvidia.com/v1")
            existing.setdefault("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
            vault_client.put_secret(self.VAULT_LLM_PATH, existing)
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

    def get_model_provider(self, model_name: str) -> str:
        return self.AVAILABLE_MODELS.get(model_name, {}).get("provider", self.default_provider)

    def supports_document_scan(self, model_name: Optional[str] = None) -> bool:
        return (model_name or self.model) in self.VISION_MODELS

    def get_vision_models(self) -> List[str]:
        return list(self.VISION_MODELS)

    def get_text_models(self) -> List[str]:
        return [m for m in self.AVAILABLE_MODELS if m not in self.VISION_MODELS]

    def get_routing_config(self) -> Dict:
        return dict(self.ROUTING)

    def get_text_chain(self) -> List[str]:
        chain = [m for m in self.ROUTING.get("text_chain", []) if m in self.AVAILABLE_MODELS]
        if not chain:
            chain = self.get_text_models()
        return chain

    def get_model_limits(self, model_name: str) -> Dict[str, int]:
        meta = self.AVAILABLE_MODELS.get(model_name, {})
        return {
            "rpm_limit": int(meta.get("rpm_limit", 20)),
            "tpm_limit": int(meta.get("tpm_limit", 8000)),
        }

    def get_model_role(self, model_name: str) -> str:
        return self.AVAILABLE_MODELS.get(model_name, {}).get("role", "backup")
