"""Files container HTTP client for product-scoped file persistence."""

import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from Connectors.vault_client import vault_client


def get_files_base_url() -> str:
    services = vault_client.get_secret("jinvexa/services")
    return (
        services.get("FILES_SERVICE_URL")
        or os.environ.get("FILES_SERVICE_URL")
        or "http://files:8003"
    ).rstrip("/")


class FilesContainerClient:
    """Reads and writes all product runtime files in the `FILES` container."""

    def __init__(self, product: str = "jinvexa", timeout: int = 30):
        self.product = product
        self.base_url = get_files_base_url()
        self.timeout = timeout

    def write_text(self, category: str, filename: str, content: str) -> str:
        resp = requests.post(
            f"{self.base_url}/files/{self.product}/{category}/text",
            json={"filename": filename, "content": content},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()["path"]

    def write_json(self, category: str, filename: str, data: Any) -> str:
        return self.write_text(category, filename, json.dumps(data, indent=2, ensure_ascii=False))

    def upload_bytes(self, category: str, filename: str, content: bytes, content_type: str = "application/octet-stream") -> str:
        resp = requests.post(
            f"{self.base_url}/files/{self.product}/{category}/upload",
            params={"custom_name": Path(filename).name},
            files={"file": (Path(filename).name, content, content_type)},
            timeout=60,
        )
        resp.raise_for_status()
        return resp.json()["path"]

    def read_bytes(self, category: str, filename: str) -> Optional[bytes]:
        clean = filename.removeprefix(f"{self.product}/{category}/").lstrip("/")
        resp = requests.get(f"{self.base_url}/files/{self.product}/{category}/{clean}", timeout=self.timeout)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.content

    def read_text(self, category: str, filename: str) -> str:
        data = self.read_bytes(category, filename)
        return data.decode("utf-8") if data is not None else ""

    def read_json(self, category: str, filename: str) -> Optional[Any]:
        raw = self.read_text(category, filename)
        if not raw:
            return None
        try:
            return json.loads(raw)
        except Exception:
            return None

    def list_files(self, category: str, suffix: Optional[str] = None) -> List[str]:
        params = {"suffix": suffix} if suffix else {}
        resp = requests.get(f"{self.base_url}/files/{self.product}/{category}", params=params, timeout=self.timeout)
        resp.raise_for_status()
        return resp.json().get("files", [])

    def delete_file(self, category: str, filename: str) -> None:
        clean = filename.removeprefix(f"{self.product}/{category}/").lstrip("/")
        requests.delete(f"{self.base_url}/files/{self.product}/{category}/{clean}", timeout=self.timeout)

    # Mentoring SQLite backed by FILES container
    def create_mentoring_conv(self, user_id: str, session_id: Optional[str], mode: str) -> str:
        resp = requests.post(
            f"{self.base_url}/sqlite/{self.product}/mentoring/conversations",
            json={"user_id": user_id, "session_id": session_id, "mode": mode},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()["conversation_id"]

    def add_mentoring_msg(self, conv_id: str, role: str, content: str) -> None:
        requests.post(
            f"{self.base_url}/sqlite/{self.product}/mentoring/conversations/{conv_id}/messages",
            json={"role": role, "content": content},
            timeout=self.timeout,
        ).raise_for_status()

    def get_mentoring_msgs(self, conv_id: str, limit: int = 20) -> List[Dict[str, Any]]:
        resp = requests.get(
            f"{self.base_url}/sqlite/{self.product}/mentoring/conversations/{conv_id}/messages",
            params={"limit": limit},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json().get("messages", [])

    def get_mentoring_conv(self, conv_id: str) -> Dict[str, Any]:
        resp = requests.get(
            f"{self.base_url}/sqlite/{self.product}/mentoring/conversations/{conv_id}",
            timeout=self.timeout,
        )
        if resp.status_code == 404:
            return {}
        resp.raise_for_status()
        return resp.json().get("info", {})

    def list_mentoring_convs(self, user_id: str) -> List[Dict[str, Any]]:
        resp = requests.get(
            f"{self.base_url}/sqlite/{self.product}/mentoring/user/{user_id}",
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json().get("conversations", [])

    def manage_mentoring_history(self, conv_id: str, max_messages: int = 50) -> None:
        requests.post(
            f"{self.base_url}/sqlite/{self.product}/mentoring/conversations/{conv_id}/manage",
            params={"max_messages": max_messages},
            timeout=self.timeout,
        ).raise_for_status()
