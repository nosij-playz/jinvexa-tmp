"""Remote Connectors/Backend clients for Agents/jinvexa."""

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
import requests

from Agents.vault_client import vault_client
from Agents.jinvexa.models.SessionMemory import SessionMemory
from Agents.jinvexa.models.UserProfile import UserProfile

_shared_async_client: Optional[httpx.AsyncClient] = None


def get_shared_async_client() -> httpx.AsyncClient:
    """Return the Agents process-wide keep-alive client for async upstream calls."""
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


def get_connectors_base_url(product: str = "jinvexa") -> str:
    services = vault_client.get_secret("jinvexa/services")
    base = (
        services.get("CONNECTORS_SERVICE_URL")
        or os.environ.get("CONNECTORS_SERVICE_URL")
        or "http://connectors:8002"
    ).rstrip("/")
    return f"{base}/{product}"


class RemoteMemoryHandler:
    """MemoryHandler client backed by Connectors/{product} (which persists files in FILES)."""

    def __init__(self, product: str = "jinvexa", timeout: int = 30):
        self.base_url = get_connectors_base_url(product)
        self.timeout = timeout

    def _req(self, method: str, path: str, **kwargs) -> requests.Response:
        kwargs.setdefault("timeout", self.timeout)
        resp = requests.request(method, f"{self.base_url}{path}", **kwargs)
        resp.raise_for_status()
        return resp

    def create_session(
        self,
        user_id: str,
        mode: str,
        extracted_data: Optional[Dict] = None,
        concepts: Optional[Dict] = None,
        knowledge_graph: Optional[Dict] = None,
        gap_analysis: Optional[Dict] = None,
        learning_plan: Optional[Dict] = None,
        user_profile: Optional[UserProfile] = None,
        initial_message: Optional[str] = None,
    ) -> SessionMemory:
        payload = {
            "user_id": str(user_id),
            "mode": mode,
            "extracted_data": extracted_data,
            "concepts": concepts,
            "knowledge_graph": knowledge_graph,
            "gap_analysis": gap_analysis,
            "learning_plan": learning_plan,
            "user_profile": user_profile.to_dict() if hasattr(user_profile, "to_dict") else user_profile,
            "initial_message": initial_message,
        }
        return SessionMemory.from_dict(self._req("POST", "/sessions", json=payload).json()["session"])

    def get_session(self, session_id: str) -> Optional[SessionMemory]:
        resp = requests.get(f"{self.base_url}/sessions/{session_id}", timeout=self.timeout)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return SessionMemory.from_dict(resp.json()["session"])

    def update_session(self, session: SessionMemory):
        self._req("PUT", f"/sessions/{session.session_id}", json={"session": session.to_dict()})

    def get_user_sessions(self, user_id: str, limit: int = 10) -> List[SessionMemory]:
        data = self._req("GET", f"/sessions/user/{user_id}", params={"limit": limit}).json()
        return [SessionMemory.from_dict(s) for s in data.get("sessions", [])]

    def add_conversation_message(self, session_id: str, role: str, message: str):
        self._req("POST", f"/sessions/{session_id}/messages", json={"role": role, "message": message})

    def get_conversation_history(self, session_id: str) -> List[Dict]:
        return self._req("GET", f"/sessions/{session_id}/messages").json().get("messages", [])

    def save_profile(self, profile: UserProfile):
        self._req("PUT", f"/profiles/{profile.user_id}", json={"profile": profile.to_dict()})

    def load_profile(self, user_id: str) -> Optional[UserProfile]:
        resp = requests.get(f"{self.base_url}/profiles/{user_id}", timeout=self.timeout)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        data = resp.json().get("profile")
        return UserProfile.from_dict(data) if data else None

    def save_lesson(self, session_id: str, topic: str, phase_title: str, lesson_text: str) -> str:
        return self._req(
            "POST",
            "/files/lessons",
            json={"session_id": session_id, "topic": topic, "phase_title": phase_title, "lesson_text": lesson_text},
        ).json().get("file_path", "")

    def get_lesson_content(self, lesson_file: str) -> str:
        return self._req("POST", "/files/lessons/read", json={"lesson_file": lesson_file}).json().get("content", "")

    def save_manifest(self, session_id: str, manifest: list, main_topic: str):
        self._req("POST", f"/files/manifests/{session_id}", json={"manifest": manifest, "main_topic": main_topic})

    def get_manifest(self, session_id: str) -> dict:
        return self._req("GET", f"/files/manifests/{session_id}").json()

    def save_audio_metadata(self, session_id: str, topic: str, audio_file: str, gender: str):
        self._req(
            "POST",
            "/files/audio/metadata",
            json={"session_id": session_id, "topic": topic, "audio_file": audio_file, "gender": gender},
        )

    def save_course_metadata(self, session_id: str, course_content: dict):
        self._req("POST", f"/files/courses/{session_id}/metadata", json={"course_content": course_content})

    def list_sessions_with_plans(self) -> list:
        return self._req("GET", "/sessions/with-plans").json().get("sessions", [])

    def save_assignment(self, assignment: dict) -> str:
        return self._req("POST", "/assignments", json={"assignment": assignment}).json().get("assignment_id", "")

    def get_assignment(self, assignment_id: str) -> Optional[dict]:
        resp = requests.get(f"{self.base_url}/assignments/{assignment_id}", timeout=self.timeout)
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json().get("assignment")

    def list_assignments(self, session_id: str) -> list:
        return self._req("GET", f"/assignments/session/{session_id}").json().get("assignments", [])

    def save_assignment_result(self, user_id: str, assignment_id: str, result: dict) -> str:
        return self._req(
            "POST",
            "/results",
            json={"user_id": str(user_id), "assignment_id": assignment_id, "result": result},
        ).json().get("path", "")

    def get_user_results(self, user_id: str) -> list:
        return self._req("GET", f"/results/user/{user_id}").json().get("results", [])

    def save_progress_summary(self, user_id: str, progress: dict) -> str:
        return self._req("POST", f"/progress/{user_id}", json={"progress": progress}).json().get("path", "")

    def create_mentoring_conversation(self, user_id: str, session_id: str = None, mode: str = "session") -> str:
        return self._req(
            "POST",
            "/mentoring/conversations",
            json={"user_id": str(user_id), "session_id": session_id, "mode": mode},
        ).json().get("conversation_id", "")

    def add_mentoring_message(self, conversation_id: str, role: str, content: str):
        self._req("POST", f"/mentoring/conversations/{conversation_id}/messages", json={"role": role, "content": content})

    def get_mentoring_conversation_history(self, conversation_id: str, limit: int = 20) -> list:
        return self._req(
            "GET", f"/mentoring/conversations/{conversation_id}/messages", params={"limit": limit}
        ).json().get("messages", [])

    def get_mentoring_conversation_info(self, conversation_id: str) -> dict:
        resp = requests.get(f"{self.base_url}/mentoring/conversations/{conversation_id}", timeout=self.timeout)
        if resp.status_code == 404:
            return {}
        resp.raise_for_status()
        return resp.json().get("info", {})

    def list_mentoring_conversations(self, user_id: str) -> list:
        return self._req("GET", f"/mentoring/conversations/user/{user_id}").json().get("conversations", [])

    def get_mentoring_session_content(self, session_id: str) -> dict:
        return self._req("GET", f"/mentoring/session-content/{session_id}").json()

    def get_mentoring_all_user_content(self, user_id: str) -> dict:
        return self._req("GET", f"/mentoring/user-content/{user_id}").json()

    def manage_mentoring_history(self, conversation_id: str):
        self._req("POST", f"/mentoring/conversations/{conversation_id}/manage")

    def get_mentoring_session_topic(self, session_id: str) -> str:
        return self._req("GET", f"/mentoring/session-topic/{session_id}").json().get("topic", "Unknown Topic")

    def garbage_collect_mentoring(
        self, max_conversation_age_days: int = 30, max_messages_per_session: int = 200
    ) -> None:
        """Remote mentoring history trimming is handled per-conversation by Connectors/FILES."""
        return None

    def close_mentoring_db(self) -> None:
        """Remote HTTP client holds no persistent local SQLite connection."""
        return None

    def list_generated_lessons(self, session_id: str) -> list:
        manifest = self.get_manifest(session_id)
        return manifest.get("watch_order", []) if isinstance(manifest, dict) else []


class RemoteDataExtractor:
    def __init__(self, product: str = "jinvexa", timeout: int = 300):
        self.base_url = get_connectors_base_url(product)
        self.timeout = timeout

    def extract(self, source: str) -> Dict[str, Any]:
        resp = requests.post(
            f"{self.base_url}/extract",
            json={"source": source, "original_source": source},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()


class RemoteTTSConnector:
    is_remote = True

    def __init__(self, product: str = "jinvexa", timeout: int = 300):
        self.base_url = get_connectors_base_url(product)
        self.timeout = timeout

    async def speak_async(self, txt: str, gender: str = "female", output: str = "speech.mp3") -> str:
        filename = Path(output).name
        resp = await get_shared_async_client().post(
            f"{self.base_url}/tts",
            json={"text": txt, "gender": gender, "filename": filename},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json().get("file_path", "")

    def speak(self, txt: str, gender: str = "female", output: str = "speech.mp3") -> str:
        filename = Path(output).name
        resp = requests.post(
            f"{self.base_url}/tts",
            json={"text": txt, "gender": gender, "filename": filename},
            timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json().get("file_path", "")


class RemoteVideoConnector:
    """Requests narrated chapter videos from the media-capable Connectors service."""

    def __init__(self, product: str = "jinvexa", timeout: int = 900):
        self.base_url = os.environ.get("MEDIA_SERVICE_URL", "http://media-worker:8005").rstrip("/")
        self.timeout = timeout

    async def render_chapter(
        self,
        session_id: str,
        topic: str,
        course_title: str,
        lesson_text: str,
        gender: str = "female",
        audio_file: Optional[str] = None,
    ) -> Dict[str, Any]:
        payload = {
            "session_id": session_id,
            "topic": topic,
            "course_title": course_title,
            "lesson_text": lesson_text,
            "gender": gender,
            "audio_file": audio_file,
        }
        response = await get_shared_async_client().post(
            f"{self.base_url}/jinvexa/video/render",
            json=payload,
            timeout=httpx.Timeout(self.timeout, connect=10),
        )
        response.raise_for_status()
        return response.json()
