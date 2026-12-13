"""HashiCorp Vault KV v2 client using AppRole or token authentication (no .env files)."""

import os
import time
import threading
import logging
from pathlib import Path
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger("VaultClient")


class VaultClient:
    """Thread-safe HashiCorp Vault HTTP API client for KV v2 secrets."""

    def __init__(
        self,
        addr: Optional[str] = None,
        mount: str = "secret",
        timeout: int = 5,
    ):
        self.addr = (addr or os.environ.get("VAULT_ADDR") or "http://vault:8200").rstrip("/")
        self.mount = mount.strip("/")
        self.timeout = timeout
        self._lock = threading.Lock()
        self._token: Optional[str] = None
        self._cache: Dict[str, tuple[float, Dict[str, Any]]] = {}

    def _read_file_if_exists(self, path_str: Optional[str]) -> Optional[str]:
        if not path_str:
            return None
        p = Path(path_str)
        if p.exists() and p.is_file():
            val = p.read_text(encoding="utf-8").strip()
            return val or None
        return None

    def _load_token_or_login(self, force_reauth: bool = False) -> Optional[str]:
        with self._lock:
            if self._token and not force_reauth:
                return self._token

            # 1. AppRole login via mounted credential files
            role_id = (
                self._read_file_if_exists(os.environ.get("VAULT_ROLE_ID_FILE"))
                or os.environ.get("VAULT_ROLE_ID")
            )
            secret_id = (
                self._read_file_if_exists(os.environ.get("VAULT_SECRET_ID_FILE"))
                or os.environ.get("VAULT_SECRET_ID")
            )

            if role_id and secret_id:
                try:
                    resp = requests.post(
                        f"{self.addr}/v1/auth/approle/login",
                        json={"role_id": role_id, "secret_id": secret_id},
                        timeout=self.timeout,
                    )
                    if resp.status_code == 200:
                        token = resp.json().get("auth", {}).get("client_token")
                        if token:
                            self._token = token
                            return self._token
                    logger.warning("Vault AppRole login failed: %s %s", resp.status_code, resp.text[:200])
                except Exception as exc:
                    logger.warning("Vault AppRole login error: %s", exc)

            # 2. Direct token or token file fallback
            token = (
                self._read_file_if_exists(os.environ.get("VAULT_TOKEN_FILE"))
                or os.environ.get("VAULT_TOKEN")
            )
            if token:
                self._token = token
                return self._token

            return None

    def _headers(self, force_reauth: bool = False) -> Dict[str, str]:
        token = self._load_token_or_login(force_reauth=force_reauth)
        return {"X-Vault-Token": token} if token else {}

    def is_healthy(self) -> bool:
        """Check if Vault is initialized, unsealed, and reachable."""
        try:
            resp = requests.get(f"{self.addr}/v1/sys/health", timeout=self.timeout)
            # 200 = initialized, unsealed, active; 429 = standby
            return resp.status_code in (200, 429)
        except Exception:
            return False

    def wait_until_ready(self, max_wait_seconds: int = 30) -> bool:
        """Wait for Vault to become ready and authenticate."""
        deadline = time.time() + max_wait_seconds
        while time.time() < deadline:
            if self.is_healthy() and self._load_token_or_login(force_reauth=True):
                return True
            time.sleep(1)
        return False

    def get_secret(self, path: str, cache_ttl: int = 30) -> Dict[str, Any]:
        """Fetch a KV v2 secret dictionary from Vault."""
        clean_path = path.strip("/")
        now = time.time()

        if cache_ttl > 0 and clean_path in self._cache:
            cached_at, cached_data = self._cache[clean_path]
            if now - cached_at < cache_ttl:
                return dict(cached_data)

        url = f"{self.addr}/v1/{self.mount}/data/{clean_path}"
        for attempt in range(2):
            headers = self._headers(force_reauth=(attempt == 1))
            if not headers:
                continue
            try:
                resp = requests.get(url, headers=headers, timeout=self.timeout)
                if resp.status_code == 200:
                    data = resp.json().get("data", {}).get("data", {}) or {}
                    self._cache[clean_path] = (now, dict(data))
                    return dict(data)
                if resp.status_code in (401, 403) and attempt == 0:
                    continue
                if resp.status_code == 404:
                    return {}
                logger.warning("Vault get_secret(%s) returned %s", clean_path, resp.status_code)
            except Exception as exc:
                logger.warning("Vault get_secret(%s) error: %s", clean_path, exc)
        return {}

    def put_secret(self, path: str, data: Dict[str, Any]) -> bool:
        """Write or update a KV v2 secret dictionary in Vault."""
        clean_path = path.strip("/")
        url = f"{self.addr}/v1/{self.mount}/data/{clean_path}"
        for attempt in range(2):
            headers = self._headers(force_reauth=(attempt == 1))
            if not headers:
                continue
            try:
                resp = requests.post(url, headers=headers, json={"data": data}, timeout=self.timeout)
                if resp.status_code in (200, 204):
                    self._cache[clean_path] = (time.time(), dict(data))
                    return True
                if resp.status_code in (401, 403) and attempt == 0:
                    continue
                logger.warning("Vault put_secret(%s) returned %s: %s", clean_path, resp.status_code, resp.text[:200])
            except Exception as exc:
                logger.warning("Vault put_secret(%s) error: %s", clean_path, exc)
        return False

    def get_value(self, path: str, key: str, default: Any = None, cache_ttl: int = 30) -> Any:
        """Fetch a single key from a Vault KV v2 secret."""
        secret = self.get_secret(path, cache_ttl=cache_ttl)
        return secret.get(key, default)


vault_client = VaultClient()
