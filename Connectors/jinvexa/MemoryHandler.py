"""Memory & persistence handler for Jinvexa backend (MongoDB + FILES container)."""

import hashlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from Connectors.jinvexa.files_client import FilesContainerClient
from Connectors.jinvexa.models.SessionMemory import SessionMemory
from Connectors.jinvexa.models.UserProfile import UserProfile

try:
    from Connectors.jinvexa.db_config import mongodb, get_collection
    MONGODB_AVAILABLE = True
except ImportError:
    MONGODB_AVAILABLE = False
    print("⚠️ MongoDB not available.")


class MemoryHandler:
    """Handles persistent memory storage: MongoDB primary with FILES container storage."""

    def __init__(self, storage_type: str = "mongodb", files_client: Optional[FilesContainerClient] = None):
        self.storage_type = storage_type
        self.files = files_client or FilesContainerClient(product="jinvexa")
        self._cache: Dict[str, SessionMemory] = {}
        self._profile_cache: Dict[str, UserProfile] = {}

        if storage_type == "mongodb":
            self._init_mongodb_storage()

        print(f"💾 MemoryHandler initialized (Storage: {self.storage_type.upper()} + FILES container)")

    def _init_mongodb_storage(self):
        if not MONGODB_AVAILABLE or not mongodb.is_connected():
            print("⚠️ MongoDB not connected. Falling back to FILES JSON storage.")
            self.storage_type = "json"
            return

        self._collections = {
            "sessions": get_collection("sessions"),
            "profiles": get_collection("profiles"),
            "lessons": get_collection("lessons"),
            "audio": get_collection("audio"),
            "manifests": get_collection("manifests"),
            "assignments": get_collection("assignments"),
            "results": get_collection("results"),
            "progress": get_collection("progress"),
            "course_metadata": get_collection("course_metadata"),
            "mentoring_conversations": get_collection("mentoring_conversations"),
            "mentoring_messages": get_collection("mentoring_messages"),
            "knowledge_graph": get_collection("knowledge_graph"),
            "dependencies": get_collection("dependencies"),
            "user_activity": get_collection("user_activity"),
        }

    def _get_collection(self, name: str):
        if self.storage_type == "mongodb" and hasattr(self, "_collections"):
            return self._collections.get(name)
        return None

    # ==================== SESSION MANAGEMENT ====================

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
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        hash_suffix = hashlib.md5(f"{user_id}{datetime.now()}".encode()).hexdigest()[:8]
        session_id = f"{user_id}_{timestamp}_{hash_suffix}"
        now = datetime.now().isoformat()

        conv_history = []
        if initial_message:
            conv_history.append({"role": "user", "message": initial_message, "timestamp": now})

        session = SessionMemory(
            session_id=session_id,
            user_id=user_id,
            mode=mode,
            created_at=now,
            last_accessed=now,
            conversation_history=conv_history,
            extracted_data=extracted_data,
            concepts=concepts,
            knowledge_graph=knowledge_graph,
            gap_analysis=gap_analysis,
            learning_plan=learning_plan,
            user_profile=user_profile.to_dict() if hasattr(user_profile, "to_dict") else user_profile,
        )

        self._cache[session_id] = session
        if self.storage_type == "mongodb":
            self._save_session_mongodb(session)
        else:
            self._save_session_json(session)
        return session

    def get_session(self, session_id: str) -> Optional[SessionMemory]:
        if session_id in self._cache:
            return self._cache[session_id]
        session = (
            self._load_session_mongodb(session_id)
            if self.storage_type == "mongodb"
            else self._load_session_json(session_id)
        )
        if session:
            self._cache[session_id] = session
        return session

    def update_session(self, session: SessionMemory):
        session.last_accessed = datetime.now().isoformat()
        self._cache[session.session_id] = session
        if self.storage_type == "mongodb":
            self._save_session_mongodb(session)
        else:
            self._save_session_json(session)

    def delete_session(self, session_id: str):
        self._cache.pop(session_id, None)
        if self.storage_type == "mongodb":
            self._delete_session_mongodb(session_id)
        else:
            self.files.delete_file("memory_storage/sessions", f"{session_id}.json")

    def get_user_sessions(self, user_id: str, limit: int = 10) -> List[SessionMemory]:
        if self.storage_type == "mongodb":
            return self._get_user_sessions_mongodb(user_id, limit)
        return self._get_user_sessions_json(user_id, limit)

    def add_conversation_message(self, session_id: str, role: str, message: str):
        session = self.get_session(session_id)
        if not session:
            raise ValueError(f"Session {session_id} not found")
        session.conversation_history.append({
            "role": role,
            "message": message,
            "timestamp": datetime.now().isoformat(),
        })
        self.update_session(session)

    def get_conversation_history(self, session_id: str) -> List[Dict]:
        session = self.get_session(session_id)
        return session.conversation_history if session else []

    def clear_conversation_history(self, session_id: str):
        session = self.get_session(session_id)
        if session:
            session.conversation_history = []
            self.update_session(session)

    # ==================== PROFILE MANAGEMENT ====================

    def save_profile(self, profile: UserProfile):
        self._profile_cache[profile.user_id] = profile
        if self.storage_type == "mongodb":
            self._save_profile_mongodb(profile)
        else:
            self._save_profile_json(profile)

    def load_profile(self, user_id: str) -> Optional[UserProfile]:
        if user_id in self._profile_cache:
            return self._profile_cache[user_id]
        profile = (
            self._load_profile_mongodb(user_id)
            if self.storage_type == "mongodb"
            else self._load_profile_json(user_id)
        )
        if profile:
            self._profile_cache[user_id] = profile
        return profile

    def delete_profile(self, user_id: str):
        self._profile_cache.pop(user_id, None)
        if self.storage_type == "mongodb":
            col = self._get_collection("profiles")
            if col is not None:
                col.delete_one({"user_id": user_id})
        else:
            self.files.delete_file("memory_storage/profiles", f"{user_id}.json")

    def list_profiles(self) -> List[str]:
        if self.storage_type == "mongodb":
            col = self._get_collection("profiles")
            if col is not None:
                return col.distinct("user_id")
        return [Path(f).stem for f in self.files.list_files("memory_storage/profiles", suffix=".json")]

    # ==================== STATS ====================

    def get_user_stats(self, user_id: str) -> Dict[str, Any]:
        sessions = self.get_user_sessions(user_id, limit=100)
        stats = {
            "user_id": user_id,
            "total_sessions": len(sessions),
            "active_sessions": len([s for s in sessions if s.learning_plan]),
            "total_conversations": sum(len(s.conversation_history) for s in sessions),
            "learning_plans": [],
            "knowledge_progress": {},
        }
        for session in sessions:
            if session.learning_plan:
                plan = session.learning_plan
                stats["learning_plans"].append({
                    "topic": plan.get("main_topic", "Unknown"),
                    "goal": plan.get("goal", "Unknown"),
                    "estimated_hours": plan.get("estimated_time_hours", 0),
                })
        profile = self.load_profile(user_id)
        if profile:
            stats["knowledge_progress"] = {
                "known_concepts": len(profile.known_concepts),
                "topics": list(profile.known_concepts.keys())[:20],
            }
        return stats

    def get_global_stats(self) -> Dict[str, Any]:
        profiles = self.list_profiles()
        total_sessions = 0
        if self.storage_type == "mongodb":
            col = self._get_collection("sessions")
            if col is not None:
                total_sessions = col.count_documents({})
        else:
            total_sessions = len(self.files.list_files("memory_storage/sessions", suffix=".json"))
        return {
            "total_users": len(profiles),
            "total_sessions": total_sessions,
            "total_conversations": total_sessions * 5,
            "learning_plans_generated": 0,
        }

    # ==================== JSON (FILES CONTAINER) HELPERS ====================

    def _parse_session_data(self, data: Dict) -> Dict:
        parsed = data.copy()
        for key in (
            "conversation_history", "extracted_data", "concepts",
            "knowledge_graph", "gap_analysis", "learning_plan",
            "user_profile", "metadata",
        ):
            if isinstance(parsed.get(key), str):
                try:
                    parsed[key] = json.loads(parsed[key])
                except Exception:
                    parsed[key] = None
        return parsed

    def _save_session_json(self, session: SessionMemory):
        data = session.to_dict()
        self.files.write_json("memory_storage/sessions", f"{session.session_id}.json", data)

    def _load_session_json(self, session_id: str) -> Optional[SessionMemory]:
        data = self.files.read_json("memory_storage/sessions", f"{session_id}.json")
        if data:
            return SessionMemory.from_dict(self._parse_session_data(data))
        return None

    def _get_user_sessions_json(self, user_id: str, limit: int = 10) -> List[SessionMemory]:
        sessions = []
        for fname in self.files.list_files("memory_storage/sessions", suffix=".json"):
            data = self.files.read_json("memory_storage/sessions", fname)
            if data and data.get("user_id") == user_id:
                sessions.append(SessionMemory.from_dict(self._parse_session_data(data)))
        sessions.sort(key=lambda x: x.created_at, reverse=True)
        return sessions[:limit]

    def _save_profile_json(self, profile: UserProfile):
        data = {
            "user_id": profile.user_id,
            "profile_data": profile.to_dict(),
            "created_at": profile.created_at,
            "updated_at": profile.updated_at,
        }
        self.files.write_json("memory_storage/profiles", f"{profile.user_id}.json", data)

    def _load_profile_json(self, user_id: str) -> Optional[UserProfile]:
        data = self.files.read_json("memory_storage/profiles", f"{user_id}.json")
        if data:
            return UserProfile.from_dict(data.get("profile_data", {}))
        return None

    # ==================== MONGODB HELPERS ====================

    def _save_session_mongodb(self, session: SessionMemory):
        col = self._get_collection("sessions")
        if col is not None:
            col.update_one({"session_id": session.session_id}, {"$set": session.to_dict()}, upsert=True)

    def _load_session_mongodb(self, session_id: str) -> Optional[SessionMemory]:
        col = self._get_collection("sessions")
        if col is None:
            return None
        data = col.find_one({"session_id": session_id})
        if data:
            data.pop("_id", None)
            return SessionMemory.from_dict(data)
        return None

    def _delete_session_mongodb(self, session_id: str):
        col = self._get_collection("sessions")
        if col is not None:
            col.delete_one({"session_id": session_id})

    def _get_user_sessions_mongodb(self, user_id: str, limit: int = 10) -> List[SessionMemory]:
        col = self._get_collection("sessions")
        if col is None:
            return []
        sessions = []
        for data in col.find({"user_id": user_id}).sort("created_at", -1).limit(limit):
            data.pop("_id", None)
            sessions.append(SessionMemory.from_dict(data))
        return sessions

    def _save_profile_mongodb(self, profile: UserProfile):
        col = self._get_collection("profiles")
        if col is not None:
            col.update_one(
                {"user_id": profile.user_id},
                {"$set": {
                    "user_id": profile.user_id,
                    "profile_data": profile.to_dict(),
                    "created_at": profile.created_at,
                    "updated_at": profile.updated_at,
                }},
                upsert=True,
            )

    def _load_profile_mongodb(self, user_id: str) -> Optional[UserProfile]:
        col = self._get_collection("profiles")
        if col is None:
            return None
        data = col.find_one({"user_id": user_id})
        if data:
            return UserProfile.from_dict(data.get("profile_data", {}))
        return None

    # ==================== LESSONS, MANIFESTS, AUDIO (FILES CONTAINER) ====================

    def save_lesson(self, session_id: str, topic: str, phase_title: str, lesson_text: str) -> str:
        safe_topic = re.sub(r"[^\w\s-]", "", topic).strip().replace(" ", "_")
        safe_topic = re.sub(r"[-\s]+", "_", safe_topic)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{session_id}_{timestamp}_{safe_topic}.txt"
        header = (
            f"Session ID: {session_id}\n"
            f"Topic: {topic}\n"
            f"Phase: {phase_title}\n"
            f"Generated: {datetime.now().isoformat()}\n"
            + "=" * 60 + "\n\n"
        )
        file_path = self.files.write_text("lessons", filename, header + lesson_text)

        if self.storage_type == "mongodb":
            col = self._get_collection("lessons")
            if col is not None:
                col.insert_one({
                    "session_id": session_id,
                    "topic": topic,
                    "phase_title": phase_title,
                    "content": lesson_text,
                    "file_path": file_path,
                    "file_size": len(lesson_text),
                    "created_at": datetime.now().isoformat(),
                })
        return file_path

    def get_lesson_content(self, lesson_file: str) -> str:
        if not lesson_file:
            return ""
        # Check FILES container first
        name = Path(lesson_file).name
        content = self.files.read_text("lessons", name)
        if content:
            return content
        # Check MongoDB if lesson_file was an ObjectId or stored path
        if self.storage_type == "mongodb":
            col = self._get_collection("lessons")
            if col is not None:
                doc = col.find_one({"file_path": lesson_file})
                if not doc:
                    try:
                        from bson import ObjectId
                        doc = col.find_one({"_id": ObjectId(lesson_file)})
                    except Exception:
                        doc = None
                if doc:
                    return doc.get("content", "")
        return ""

    def save_manifest(self, session_id: str, manifest: list, main_topic: str):
        manifest_data = {
            "session_id": session_id,
            "main_topic": main_topic,
            "generated_at": datetime.now().isoformat(),
            "total_lessons": len(manifest),
            "watch_order": manifest,
        }
        # Always persist manifest + watch_order in FILES container
        self.files.write_json("manifests", f"{session_id}_manifest.json", manifest_data)

        lines = [
            f"Course: {main_topic}",
            f"Session: {session_id}",
            f"Generated: {datetime.now().isoformat()}",
            "=" * 60,
            "",
            "📚 WATCH ORDER",
            "",
        ]
        for item in manifest:
            order = item.get("order", 0)
            phase = item.get("phase", "")
            topic = item.get("topic", "")
            ctype = item.get("content_type", "text")
            gender = item.get("gender", "")
            icon = f"🎧 ({gender})" if ctype == "audio" else "📄"
            lines.extend([f"{order}. {icon} {topic}", f"   Phase: {phase}", f"   Type: {ctype.upper()}", ""])
        self.files.write_text("manifests", f"{session_id}_watch_order.txt", "\n".join(lines))

        if self.storage_type == "mongodb":
            col = self._get_collection("manifests")
            if col is not None:
                col.update_one({"session_id": session_id}, {"$set": manifest_data}, upsert=True)

    def get_manifest(self, session_id: str) -> dict:
        if self.storage_type == "mongodb":
            col = self._get_collection("manifests")
            if col is not None:
                data = col.find_one({"session_id": session_id})
                if data:
                    data.pop("_id", None)
                    return data
        return self.files.read_json("manifests", f"{session_id}_manifest.json") or {}

    def save_audio_metadata(self, session_id: str, topic: str, audio_file: str, gender: str):
        doc = {
            "session_id": session_id,
            "topic": topic,
            "gender": gender,
            "file_path": audio_file,
            "created_at": datetime.now().isoformat(),
        }
        if self.storage_type == "mongodb":
            col = self._get_collection("audio")
            if col is not None:
                col.insert_one(doc)
        meta_name = f"{session_id}_audio_metadata.json"
        existing = self.files.read_json("audio", meta_name) or {}
        existing.setdefault(session_id, []).append({
            "topic": topic,
            "generated_at": doc["created_at"],
            "gender": gender,
            "file": audio_file,
        })
        self.files.write_json("audio", meta_name, existing)

    def save_course_metadata(self, session_id: str, course_content: dict):
        self.files.write_json("lessons", f"{session_id}_course_metadata.json", course_content)
        if self.storage_type == "mongodb":
            col = self._get_collection("course_metadata")
            if col is not None:
                col.update_one({"session_id": session_id}, {"$set": course_content}, upsert=True)

    def list_sessions_with_plans(self) -> list:
        sessions = []
        if self.storage_type == "mongodb":
            col = self._get_collection("sessions")
            if col is not None:
                try:
                    for data in col.find({"learning_plan": {"$exists": True, "$ne": None}}):
                        data.pop("_id", None)
                        lp = data.get("learning_plan")
                        if isinstance(lp, str):
                            try:
                                lp = json.loads(lp)
                            except Exception:
                                continue
                        if lp and isinstance(lp, dict):
                            sessions.append({
                                "session_id": data.get("session_id", ""),
                                "user_id": data.get("user_id", ""),
                                "mode": data.get("mode", ""),
                                "created_at": data.get("created_at", ""),
                                "main_topic": lp.get("main_topic", "Unknown"),
                                "goal": lp.get("goal", ""),
                                "total_hours": lp.get("estimated_time_hours", 0),
                                "phase_count": len(lp.get("roadmap", [])),
                                "learning_plan": lp,
                            })
                    return sessions
                except Exception as exc:
                    print(f"⚠️ MongoDB query error in list_sessions_with_plans: {exc}")

        for fname in self.files.list_files("memory_storage/sessions", suffix=".json"):
            data = self.files.read_json("memory_storage/sessions", fname)
            if not data:
                continue
            lp = data.get("learning_plan")
            if isinstance(lp, str):
                try:
                    lp = json.loads(lp)
                except Exception:
                    continue
            if lp and isinstance(lp, dict):
                sessions.append({
                    "session_id": data.get("session_id", ""),
                    "user_id": data.get("user_id", ""),
                    "mode": data.get("mode", ""),
                    "created_at": data.get("created_at", ""),
                    "main_topic": lp.get("main_topic", "Unknown"),
                    "goal": lp.get("goal", ""),
                    "total_hours": lp.get("estimated_time_hours", 0),
                    "phase_count": len(lp.get("roadmap", [])),
                    "learning_plan": lp,
                })
        return sessions

    # ==================== ASSIGNMENTS & RESULTS ====================

    def save_assignment(self, assignment: dict) -> str:
        session_id = assignment.get("session_id", "unknown")
        assignment_id = assignment.get("assignment_id", "unknown")
        path = self.files.write_json(f"assignments/sessions/{session_id}", f"{assignment_id}.json", assignment)
        if self.storage_type == "mongodb":
            col = self._get_collection("assignments")
            if col is not None:
                col.update_one({"assignment_id": assignment_id}, {"$set": assignment}, upsert=True)
                return assignment_id
        return path

    def get_assignment(self, assignment_id: str) -> Optional[dict]:
        if self.storage_type == "mongodb":
            col = self._get_collection("assignments")
            if col is not None:
                data = col.find_one({"assignment_id": assignment_id})
                if data:
                    data.pop("_id", None)
                    return data
        for fname in self.files.list_files("assignments/sessions", suffix=".json"):
            if Path(fname).name == f"{assignment_id}.json":
                return self.files.read_json("assignments/sessions", fname)
        return None

    def list_assignments(self, session_id: str) -> list:
        assignments = []
        if self.storage_type == "mongodb":
            col = self._get_collection("assignments")
            if col is not None:
                for data in col.find({"session_id": session_id}):
                    assignments.append({
                        "assignment_id": data.get("assignment_id", ""),
                        "generated_at": data.get("generated_at", ""),
                        "total_questions": data.get("total_questions", 0),
                        "difficulty": data.get("difficulty", "intermediate"),
                    })
                return sorted(assignments, key=lambda x: x.get("generated_at", ""), reverse=True)
        for fname in self.files.list_files(f"assignments/sessions/{session_id}", suffix=".json"):
            data = self.files.read_json(f"assignments/sessions/{session_id}", fname)
            if data:
                assignments.append({
                    "assignment_id": data.get("assignment_id", ""),
                    "generated_at": data.get("generated_at", ""),
                    "total_questions": data.get("total_questions", 0),
                    "difficulty": data.get("difficulty", "intermediate"),
                })
        return sorted(assignments, key=lambda x: x.get("generated_at", ""), reverse=True)

    def save_assignment_result(self, user_id: str, assignment_id: str, result: dict) -> str:
        path = self.files.write_json(f"assignments/results/{user_id}", f"{assignment_id}_result.json", result)
        if self.storage_type == "mongodb":
            col = self._get_collection("results")
            if col is not None:
                doc = dict(result)
                doc["user_id"] = user_id
                doc["assignment_id"] = assignment_id
                doc["evaluated_at"] = datetime.now().isoformat()
                col.insert_one(doc)
        self._update_profile_with_result(user_id, assignment_id, result)
        return path

    def _update_profile_with_result(self, user_id: str, assignment_id: str, result: dict):
        profile = self.load_profile(user_id)
        if profile:
            profile.assignments.append({
                "assignment_id": assignment_id,
                "score": result.get("scores", {}).get("total", {}).get("percentage", 0),
                "grade": result.get("scores", {}).get("total", {}).get("grade", "N/A"),
                "date": datetime.now().isoformat(),
            })
            self.save_profile(profile)

    def get_user_results(self, user_id: str) -> list:
        if self.storage_type == "mongodb":
            col = self._get_collection("results")
            if col is not None:
                out = []
                for data in col.find({"user_id": user_id}).sort("evaluated_at", -1):
                    data.pop("_id", None)
                    out.append(data)
                return out
        results = []
        for fname in sorted(self.files.list_files(f"assignments/results/{user_id}", suffix=".json"), reverse=True):
            data = self.files.read_json(f"assignments/results/{user_id}", fname)
            if data:
                results.append(data)
        return results

    def save_progress_summary(self, user_id: str, progress: dict) -> str:
        path = self.files.write_json("assignments/progress", f"{user_id}_progress.json", progress)
        if self.storage_type == "mongodb":
            col = self._get_collection("progress")
            if col is not None:
                doc = dict(progress)
                doc["user_id"] = user_id
                doc["updated_at"] = datetime.now().isoformat()
                col.update_one({"user_id": user_id}, {"$set": doc}, upsert=True)
        return path

    # ==================== MENTORING (SQLITE IN FILES CONTAINER) ====================

    def create_mentoring_conversation(self, user_id: str, session_id: str = None, mode: str = "session") -> str:
        if mode == "full" and session_id is None:
            session_id = f"all_sessions_{user_id}"
        return self.files.create_mentoring_conv(user_id, session_id, mode)

    def add_mentoring_message(self, conversation_id: str, role: str, content: str):
        self.files.add_mentoring_msg(conversation_id, role, content)

    def get_mentoring_conversation_history(self, conversation_id: str, limit: int = 20) -> list:
        return self.files.get_mentoring_msgs(conversation_id, limit=limit)

    def get_mentoring_conversation_info(self, conversation_id: str) -> dict:
        return self.files.get_mentoring_conv(conversation_id)

    def list_mentoring_conversations(self, user_id: str) -> list:
        convs = self.files.list_mentoring_convs(user_id)
        for conv in convs:
            sid = conv.get("session_id")
            conv["topic"] = self.get_mentoring_session_topic(sid) if sid else "All Sessions"
        return convs

    def manage_mentoring_history(self, conversation_id: str):
        self.files.manage_mentoring_history(conversation_id)

    def get_mentoring_session_topic(self, session_id: str) -> str:
        if not session_id:
            return "Unknown"
        manifest = self.get_manifest(session_id)
        return manifest.get("main_topic", "Unknown")

    def get_mentoring_session_content(self, session_id: str) -> dict:
        manifest = self.get_manifest(session_id)
        if not manifest:
            return {"content": "", "topics": [], "phases": []}
        watch_order = manifest.get("watch_order", [])
        topics = [item.get("topic", "") for item in watch_order if item.get("topic")]
        phases = list({item.get("phase", "") for item in watch_order if item.get("phase")})
        parts = []
        for item in watch_order[:10]:
            text_file = item.get("text_file", "")
            if text_file:
                txt = self.get_lesson_content(text_file)
                if txt:
                    parts.append(f"Topic: {item.get('topic', '')}")
                    parts.append(txt[:1000])
        return {
            "content": "\n\n".join(parts)[:50000],
            "topics": topics[:20],
            "phases": phases[:10],
        }

    def get_mentoring_all_user_content(self, user_id: str) -> dict:
        all_topics, all_phases, all_content = [], [], []
        for session in self.get_user_sessions(user_id):
            c = self.get_mentoring_session_content(session.session_id)
            if c.get("content"):
                all_content.append(f"Session: {session.session_id[:20]}...")
                all_content.append(c["content"])
                all_topics.extend(c.get("topics", []))
                all_phases.extend(c.get("phases", []))
        return {
            "content": "\n\n".join(all_content)[:100000],
            "topics": list(set(all_topics))[:30],
            "phases": list(set(all_phases))[:15],
        }
