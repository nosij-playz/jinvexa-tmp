"""Self-contained HTTP clients and models for App/jinvexa."""

import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import requests

from App.vault_client import vault_client

_shared_async_client: Optional[httpx.AsyncClient] = None


def get_shared_async_client() -> httpx.AsyncClient:
    """Return the App process-wide keep-alive client for async upstream calls."""
    global _shared_async_client
    if _shared_async_client is None or _shared_async_client.is_closed:
        _shared_async_client = httpx.AsyncClient(
            timeout=httpx.Timeout(60.0, connect=10.0),
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=20, keepalive_expiry=30.0),
        )
    return _shared_async_client


async def close_shared_async_client() -> None:
    global _shared_async_client
    if _shared_async_client is not None and not _shared_async_client.is_closed:
        await _shared_async_client.aclose()
    _shared_async_client = None


def _service_base(key: str, default: str, product: str = "jinvexa") -> str:
    services = vault_client.get_secret("jinvexa/services")
    base = (services.get(key) or os.environ.get(key) or default).rstrip("/")
    return f"{base}/{product}"


def _service_root(key: str, default: str) -> str:
    services = vault_client.get_secret("jinvexa/services")
    return (services.get(key) or os.environ.get(key) or default).rstrip("/")


@dataclass
class UserProfile:
    user_id: str
    known_concepts: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    learning_history: List[Dict] = field(default_factory=list)
    goals: List[str] = field(default_factory=list)
    assignments: List[Dict] = field(default_factory=list)
    preferred_depth: str = "intermediate"
    preferred_language: str = "en"
    learning_pace: str = "moderate"
    created_at: str = field(default_factory=lambda: datetime.now().isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> Dict:
        return {
            "user_id": self.user_id,
            "known_concepts": self.known_concepts,
            "learning_history": self.learning_history,
            "goals": self.goals,
            "assignments": self.assignments,
            "preferred_depth": self.preferred_depth,
            "preferred_language": self.preferred_language,
            "learning_pace": self.learning_pace,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "UserProfile":
        return cls(**data)


@dataclass
class SessionMemory:
    session_id: str
    user_id: str
    mode: str
    created_at: str
    last_accessed: str
    conversation_history: List[Dict]
    extracted_data: Optional[Dict] = None
    concepts: Optional[Dict] = None
    knowledge_graph: Optional[Dict] = None
    gap_analysis: Optional[Dict] = None
    learning_plan: Optional[Dict] = None
    user_profile: Optional[Dict] = None
    metadata: Dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Dict) -> "SessionMemory":
        return cls(**data)


class AuthClient:
    def __init__(self, product: str = "jinvexa", timeout: int = 20):
        self.base_url = _service_base("CONNECTORS_SERVICE_URL", "http://connectors:8002", product)
        self.timeout = timeout

    def authenticate(self, username: str, password: str) -> Optional[int]:
        r = requests.post(f"{self.base_url}/auth/authenticate", json={"username": username, "password": password}, timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("user_id")

    def list_users(self) -> List[Dict]:
        r = requests.get(f"{self.base_url}/auth/users", timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("users", [])

    def add_user(self, username: str, password: str) -> Optional[int]:
        r = requests.post(f"{self.base_url}/auth/users", json={"username": username, "password": password}, timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("user_id")


class BackendClient:
    def __init__(self, product: str = "jinvexa", timeout: int = 30):
        self.base_url = _service_base("CONNECTORS_SERVICE_URL", "http://connectors:8002", product)
        self.timeout = timeout

    def load_profile(self, user_id: str) -> Optional[UserProfile]:
        r = requests.get(f"{self.base_url}/profiles/{user_id}", timeout=self.timeout)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return UserProfile.from_dict(r.json()["profile"])

    def save_profile(self, profile: UserProfile) -> None:
        requests.put(f"{self.base_url}/profiles/{profile.user_id}", json={"profile": profile.to_dict()}, timeout=self.timeout).raise_for_status()

    def get_user_stats(self, user_id: str) -> Dict[str, Any]:
        r = requests.get(f"{self.base_url}/stats/user/{user_id}", timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def get_user_sessions(self, user_id: str, limit: int = 10) -> List[SessionMemory]:
        r = requests.get(f"{self.base_url}/sessions/user/{user_id}", params={"limit": limit}, timeout=self.timeout)
        r.raise_for_status()
        return [SessionMemory.from_dict(s) for s in r.json().get("sessions", [])]

    def get_session(self, session_id: str) -> Optional[SessionMemory]:
        r = requests.get(f"{self.base_url}/sessions/{session_id}", timeout=self.timeout)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return SessionMemory.from_dict(r.json()["session"])

    def delete_session(self, session_id: str) -> bool:
        r = requests.delete(f"{self.base_url}/sessions/{session_id}", timeout=self.timeout)
        r.raise_for_status()
        return True

    def get_manifest(self, session_id: str) -> dict:
        r = requests.get(f"{self.base_url}/files/manifests/{session_id}", timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    def get_lesson_content(self, lesson_file: str) -> str:
        r = requests.post(f"{self.base_url}/files/lessons/read", json={"lesson_file": lesson_file}, timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("content", "")

    def upload_source_file(self, local_path: str) -> Dict[str, Any]:
        p = Path(local_path)
        with open(p, "rb") as f:
            r = requests.post(f"{self.base_url}/files/uploads", files={"file": (p.name, f, "application/octet-stream")}, timeout=60)
        r.raise_for_status()
        return r.json()

    def upload_source_bytes(self, filename: str, content: bytes, content_type: str = "application/octet-stream") -> Dict[str, Any]:
        r = requests.post(
            f"{self.base_url}/files/uploads",
            files={"file": (Path(filename or "upload.bin").name, content, content_type or "application/octet-stream")},
            timeout=60,
        )
        r.raise_for_status()
        return r.json()

    def list_assignments(self, session_id: str) -> List[Dict[str, Any]]:
        r = requests.get(f"{self.base_url}/assignments/session/{session_id}", timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("assignments", [])

    def get_assignment(self, assignment_id: str) -> Optional[Dict[str, Any]]:
        r = requests.get(f"{self.base_url}/assignments/{assignment_id}", timeout=self.timeout)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json().get("assignment")

    def get_user_results(self, user_id: str) -> List[Dict[str, Any]]:
        r = requests.get(f"{self.base_url}/results/user/{user_id}", timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("results", [])

    def get_mentoring_messages(self, conversation_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        r = requests.get(
            f"{self.base_url}/mentoring/conversations/{conversation_id}/messages",
            params={"limit": limit},
            timeout=self.timeout,
        )
        r.raise_for_status()
        return r.json().get("messages", [])

    def extract(self, source: str) -> Dict[str, Any]:
        r = requests.post(f"{self.base_url}/extract", json={"source": source, "original_source": source}, timeout=120)
        r.raise_for_status()
        return r.json()


class FilesProxyClient:
    """Streams generated audio and artifact files from the internal FILES container."""

    def __init__(self, product: str = "jinvexa", timeout: int = 60):
        self.product = product
        self.root_url = _service_root("FILES_SERVICE_URL", "http://files:8003")
        self.timeout = timeout

    def fetch_file(
        self,
        category: str,
        filename: str,
        range_header: Optional[str] = None,
        stream: bool = False,
    ) -> requests.Response:
        clean_name = filename.lstrip("/")
        prefix = f"{self.product}/{category}/"
        if clean_name.startswith(prefix):
            clean_name = clean_name[len(prefix):]
        headers = {"Range": range_header} if range_header else None
        return requests.get(
            f"{self.root_url}/files/{self.product}/{category}/{clean_name}",
            timeout=self.timeout,
            headers=headers,
            stream=stream,
        )

class AgentsClient:
    def __init__(self, product: str = "jinvexa", timeout: int = 900):
        self.base_url = _service_base("AGENTS_SERVICE_URL", "http://agents:8001", product)
        self.timeout = timeout

    async def _post(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        r = await get_shared_async_client().post(f"{self.base_url}{path}", json=payload, timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    async def _get(self, path: str) -> Dict[str, Any]:
        r = await get_shared_async_client().get(f"{self.base_url}{path}", timeout=self.timeout)
        r.raise_for_status()
        return r.json()

    async def get_model_info(self) -> Dict[str, Any]:
        return await self._get("/models")

    async def select_model(self, model_name: str) -> Dict[str, Any]:
        return await self._post("/models/select", {"model_name": model_name})

    async def start_goal_conversation(self, user_id: str, goal_statement: str) -> Dict[str, Any]:
        return await self._post("/discovery/goal/start", {"user_id": user_id, "goal": goal_statement})

    async def start_reference_conversation(self, user_id: str, source: str) -> Dict[str, Any]:
        return await self._post("/discovery/reference/start", {"user_id": user_id, "source": source})

    async def process_answer(self, session_id: str, answer: str, question_index: int) -> Dict[str, Any]:
        return await self._post("/discovery/answer", {"session_id": session_id, "answer": answer, "question_index": question_index})

    async def continue_conversation(self, session_id: str, message: str) -> Dict[str, Any]:
        return await self._post("/discovery/continue", {"session_id": session_id, "message": message})

    async def get_session_summary(self, session_id: str) -> Dict[str, Any]:
        return await self._get(f"/discovery/session/{session_id}/summary")

    async def list_teaching_sessions(self) -> List[Dict[str, Any]]:
        return (await self._get("/teaching/sessions")).get("sessions", [])

    async def generate_course(self, session_id: str, target_weeks: int = 4) -> Dict[str, Any]:
        return await self._post("/teaching/generate", {"session_id": session_id, "target_weeks": target_weeks})

    async def get_teaching_status(self, session_id: str) -> Dict[str, Any]:
        return await self._get(f"/teaching/status/{session_id}")

    async def generate_assignment(self, session_id: str, user_id: str) -> Dict[str, Any]:
        return await self._post("/assignments/generate", {"session_id": session_id, "user_id": user_id})

    async def evaluate_assignment(self, assignment_id: str, user_answers: Dict[str, Any], user_id: str) -> Dict[str, Any]:
        return await self._post("/assignments/evaluate", {"assignment_id": assignment_id, "user_answers": user_answers, "user_id": user_id})

    async def get_user_progress(self, user_id: str) -> Dict[str, Any]:
        return await self._get(f"/assignments/progress/{user_id}")

    async def get_certificate_eligibility(self, user_id: str) -> Dict[str, Any]:
        return await self._get(f"/assignments/certificate/{user_id}")

    async def save_progress_summary(self, user_id: str) -> Dict[str, Any]:
        return await self._post(f"/assignments/progress/{user_id}/save", {})

    async def mentoring_chat(self, user_id: str, message: str, conversation_id: Optional[str], session_id: Optional[str], mode: str) -> Dict[str, Any]:
        return await self._post("/mentoring/chat", {"user_id": user_id, "message": message, "conversation_id": conversation_id, "session_id": session_id, "mode": mode})

    async def list_mentoring_conversations(self, user_id: str) -> List[Dict[str, Any]]:
        return (await self._get(f"/mentoring/conversations/{user_id}")).get("conversations", [])

    async def get_mentoring_conversation_info(self, conversation_id: str) -> Dict[str, Any]:
        return await self._get(f"/mentoring/conversations/{conversation_id}/info")

    async def get_mentoring_session_topic(self, session_id: str) -> str:
        return (await self._get(f"/mentoring/session-topic/{session_id}")).get("topic", "Unknown Topic")
