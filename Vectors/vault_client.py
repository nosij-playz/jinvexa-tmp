"""Minimal HashiCorp Vault KV v2 client for Vectors service (reads Postgres credentials)."""

import os
import threading
from pathlib import Path
from typing import Any, Dict, Optional

import requests


class VaultClient:
    def __init__(self, addr: Optional[str] = None, mount: str = "secret", timeout: int = 5):
        self.addr = (addr or os.environ.get("VAULT_ADDR") or "http://vault:8200").rstrip("/")
        self.mount = mount.strip("/")
        self.timeout = timeout
        self._lock = threading.Lock()
        self._token: Optional[str] = None

    def _read_file(self, path_str: Optional[str]) -> Optional[str]:
        if not path_str:
            return None
        p = Path(path_str)
        if p.exists() and p.is_file():
            val = p.read_text(encoding="utf-8").strip()
            return val or None
        return None

    def _login(self) -> Optional[str]:
        with self._lock:
            if self._token:
                return self._token
            role_id = self._read_file(os.environ.get("VAULT_ROLE_ID_FILE")) or os.environ.get("VAULT_ROLE_ID")
            secret_id = self._read_file(os.environ.get("VAULT_SECRET_ID_FILE")) or os.environ.get("VAULT_SECRET_ID")
            if role_id and secret_id:
                r = requests.post(
                    f"{self.addr}/v1/auth/approle/login",
                    json={"role_id": role_id, "secret_id": secret_id},
                    timeout=self.timeout,
                )
                if r.status_code == 200:
                    tok = r.json().get("auth", {}).get("client_token")
                    if tok:
                        self._token = tok
                        return tok
            return None

    def get_secret(self, path: str) -> Dict[str, Any]:
        tok = self._login()
        if not tok:
            return {}
        r = requests.get(
            f"{self.addr}/v1/{self.mount}/data/{path.strip('/')}",
            headers={"X-Vault-Token": tok},
            timeout=self.timeout,
        )
        if r.status_code == 200:
            return (r.json().get("data") or {}).get("data") or {}
        return {}


vault_client = VaultClient()
