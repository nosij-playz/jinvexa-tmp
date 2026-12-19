"""Jinvexa interactive CLI inside the App container."""

import asyncio
import codecs
import json
import logging
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from App.vault_client import vault_client
from App.jinvexa.clients import AgentsClient, AuthClient, BackendClient, UserProfile

logging.getLogger("httpx").setLevel(logging.WARNING)


class JinvexaApp:
    """Main interactive CLI orchestrator for Jinvexa Learning Platform."""

    def __init__(self):
        self._setup_logging()
        self.terminal_width = self._get_terminal_width()

        vault_client.wait_until_ready(max_wait_seconds=30)

        storage_cfg = vault_client.get_secret("jinvexa/storage")
        llm_cfg = vault_client.get_secret("jinvexa/llm")
        self.storage_type = storage_cfg.get("STORAGE_TYPE", "postgres")
        self.model = llm_cfg.get("MODEL") or "nvidia/nemotron-3.5-lightning-30b-a3b"

        self.auth = AuthClient(product="jinvexa")
        self.backend = BackendClient(product="jinvexa")
        self.agents = AgentsClient(product="jinvexa")

        self.current_user_id: Optional[int] = None
        self.current_username: Optional[str] = None

    def display_login(self) -> bool:
        self.show_section("🔐 JINVEXA LOGIN")

        users = self.auth.list_users()
        if users:
            self.show_message(f"\n📋 Available users: {', '.join(u.get('username') for u in users)}")
        else:
            self.show_message("\n📋 No users found. Creating default users...")
            for u, p in [("admin", "admin123"), ("alice", "alice123"), ("bob", "bob123"), ("carol", "carol123"), ("testuser", "test123")]:
                self.auth.add_user(u, p)
            users = self.auth.list_users()
            self.show_message(f"\n📋 Available users: {', '.join(u.get('username') for u in users)}")

        self.show_message("   (Users & secrets managed via Connectors, FILES & Vault containers)\n")

        max_attempts = 3
        attempts = 0
        while attempts < max_attempts:
            username = self.get_user_input("👤 Username")
            password = self.get_user_input("🔑 Password")
            user_id = self.auth.authenticate(username, password)
            if user_id:
                self.current_user_id = user_id
                self.current_username = username
                self.show_message(f"\n✅ Welcome back, {username}! 🎉")
                self.show_section("", char="=")
                return True
            attempts += 1
            self.show_message(f"❌ Invalid username or password. {max_attempts - attempts} attempts remaining.", "WARNING")

        self.show_message("\n❌ Too many failed attempts. Exiting...", "ERROR")
        return False

    def display_banner(self):
        username = self.current_username or "Not Logged In"
        user_id = self.current_user_id or "N/A"
        print(f"""
╔══════════════════════════════════════════════════════════════════╗
║                                                                  ║
║         🧠  J I N V E X A  L E A R N I N G  A I               ║
║                                                                  ║
║     "Tell me what you want to become.                           ║
║      I'll build your university."                               ║
║                                                                  ║
║     🤖 Brain: {self.model:<20}                       ║
║     💾 Storage: {self.storage_type.upper():<8} (FILES Container)      ║
║     🔐 Secrets: VAULT (AppRole)                                  ║
║     👤 User: {username} (ID: {user_id})                         ║
║                                                                  ║
╚══════════════════════════════════════════════════════════════════╝
        """)

    def _setup_logging(self):
        fmt = logging.Formatter("[%(levelname)s] %(name)s: %(message)s")
        if sys.platform == "win32":
            for stream in ("stdout", "stderr"):
                try:
                    setattr(sys, stream, codecs.getwriter("utf-8")(getattr(sys, stream).buffer, "strict"))
                except Exception:
                    pass
        ch = logging.StreamHandler(sys.stdout)
        ch.setFormatter(fmt)
        ch.setLevel(logging.INFO)
        fh = logging.FileHandler("/tmp/jinvexa.log", encoding="utf-8")
        fh.setFormatter(fmt)
        fh.setLevel(logging.INFO)
        root = logging.getLogger()
        root.setLevel(logging.INFO)
        root.handlers.clear()
        root.addHandler(ch)
        root.addHandler(fh)
        file_only = logging.getLogger("AppFile")
        file_only.setLevel(logging.INFO)
        file_only.propagate = False
        file_only.handlers.clear()
        file_only.addHandler(fh)

    def get_user_input(self, prompt: str, default: str = "") -> str:
        if default:
            val = input(f"{prompt} (default: {default}): ").strip()
            return val if val else default
        return input(f"{prompt}: ").strip()

    def show_message(self, message: str, level: str = "INFO", log_only: bool = False):
        logging.getLogger("AppFile").info(message)
        if not log_only:
            print(message)

    def show_section(self, title: str, char: str = "─", length: int = 60):
        if not title:
            print(f"\n{char * length}")
            return
        padding = max(0, length - len(title) - 4)
        print(f"\n{char * 2} {title} {char * padding}")

    def _get_terminal_width(self) -> int:
        try:
            return shutil.get_terminal_size().columns
        except Exception:
            return 80

    def show_menu(self, options: List[Dict], title: str = "Jinvexa Learning Platform"):
        width = min(max(40, self.terminal_width - 4), 80)
        title_text = f" {title} "
        right_len = max(0, width - len(title_text) - 6)
        print(f"  ┌─{title_text}{'─' * right_len}")
        print("  │")
        categories: Dict[str, List[Dict]] = {}
        for opt in options:
            categories.setdefault(opt.get("category", "General"), []).append(opt)
        for i, (cat, items) in enumerate(categories.items()):
            print(f"  │  {cat}")
            for item in items:
                desc = item.get("desc", "")
                print(f"  │    {item['num']}.  {item['name']} ({desc})" if desc else f"  │    {item['num']}.  {item['name']}")
            if i < len(categories) - 1:
                print("  │")
        print("  │")
        print("  └" + "─" * (width + 1))

    # ==================== MODE METHODS ====================

    async def run_mode_1_goal(self):
        user_id = str(self.current_user_id or "1")
        username = self.current_username or "User"
        self.show_section("📚 MODE 1: Goal-Based Learning")
        goal = self.get_user_input("\n🎯 What do you want to learn?", "e.g., 'I want to become an AI Engineer'")
        if not goal:
            return
        profile = self.backend.load_profile(user_id)
        if not profile:
            profile = UserProfile(user_id=user_id)
            self.backend.save_profile(profile)
            self.show_message(f"🆕 Created new profile for '{username}' (ID: {user_id})")
        else:
            self.show_message(f"✅ Loaded existing profile for '{username}' (ID: {user_id}) ({len(profile.known_concepts)} concepts)")

        started = await self.agents.start_goal_conversation(user_id=user_id, goal_statement=goal)
        await self._interactive_discovery(user_id, started)

    async def run_mode_2_reference(self):
        user_id = str(self.current_user_id or "1")
        username = self.current_username or "User"
        self.show_section("📚 MODE 2: Reference-Based Learning")
        source = self.get_user_input("\n📎 Enter URL, file path, or YouTube link")
        if not source:
            return

        effective_source = source
        if not (source.startswith("http://") or source.startswith("https://") or source.startswith("file://")):
            local_path = Path(source)
            if not local_path.exists():
                self.show_message(f"❌ File not found: {source}", "ERROR")
                return
            upload_info = self.backend.upload_source_file(str(local_path))
            effective_source = f"file://{upload_info['file_id']}"

        self.show_message("\n🔄 Extracting content (Connectors Container)...")
        try:
            result = self.backend.extract(effective_source)
            self.show_message(f"✅ Type: {result.get('type', 'unknown')}")
            content = (result.get("data") or {}).get("content", "")
            if content:
                self.show_message(f"\n📄 Content length: {len(content)} chars")
        except Exception as exc:
            self.show_message(f"❌ Extraction failed: {exc}", "ERROR")
            return

        profile = self.backend.load_profile(user_id)
        if not profile:
            profile = UserProfile(user_id=user_id)
            self.backend.save_profile(profile)
        started = await self.agents.start_reference_conversation(user_id=user_id, source=effective_source)
        await self._interactive_discovery(user_id, started)

    async def _interactive_discovery(self, user_id: str, started: Dict[str, Any]):
        conversation = started.get("conversation", [])
        questions = started.get("questions", [])
        session_id = started.get("session_id")

        self.show_section("💬 DISCOVERY CONVERSATION")
        for msg in conversation:
            role = "🤖 Agent" if msg.get("role") == "agent" else "👤 You"
            self.show_message(f"\n[{role}]: {msg.get('message', msg.get('question', str(msg)))}")

        self.show_section("💬 INTERACTIVE DISCOVERY")
        self.show_message("Type 'quit' to skip questions and generate plan\n")
        answered = 0
        total_questions = len(questions) if questions else 0
        while answered < total_questions:
            user_input = self.get_user_input("\n👤 Your answer")
            if user_input.lower() in ["quit", "exit", "done"]:
                break
            if not user_input:
                continue
            result = await self.agents.process_answer(session_id=session_id, answer=user_input, question_index=answered)
            if result.get("type") == "plan_ready":
                self.show_message("\n✅ Great! Learning plan generated!\n")
                if result.get("plan"):
                    self._display_plan(result["plan"])
                break
            elif result.get("type") == "next_question":
                answered += 1
                self.show_message(f"\n🤖 Agent: {result.get('question')}")
            elif result.get("error"):
                self.show_message(f"❌ {result['error']}", "ERROR")
                break

        stats = self.backend.get_user_stats(user_id)
        self.show_message(f"\n📊 Sessions: {stats['total_sessions']} | Messages: {stats['total_conversations']}")

    def _display_plan(self, plan: Dict[str, Any]):
        self.show_section("📚 YOUR PERSONALIZED LEARNING PLAN")
        self.show_message(f"\n📌 Topic: {plan.get('main_topic', 'Unknown')}")
        self.show_message(f"🎯 Goal: {plan.get('goal', '')}")
        self.show_message(f"⏱️ Time: {plan.get('estimated_time_hours', 0)} hours")
        for phase in plan.get("roadmap", []):
            self.show_message(f"\n  📍 Phase {phase.get('phase_number')}: {phase.get('title')}")
            if phase.get("topics"):
                self.show_message(f"     Topics: {', '.join(phase['topics'])}")

    async def run_show_stats(self):
        user_id = str(self.current_user_id or "1")
        stats = self.backend.get_user_stats(user_id)
        self.show_section("📊 USER LEARNING STATISTICS")
        self.show_message(f"   Sessions: {stats['total_sessions']} | Messages: {stats['total_conversations']}")

    async def run_view_sessions(self):
        user_id = str(self.current_user_id or "1")
        sessions = self.backend.get_user_sessions(user_id)
        self.show_section("📋 USER SESSIONS")
        if not sessions:
            self.show_message("No sessions found.")
            return
        for i, s in enumerate(sessions, 1):
            topic = s.concepts.get("main_topic", "Unknown") if isinstance(s.concepts, dict) else "Unknown"
            self.show_message(f"{i}. {s.session_id[:20]}... ({s.mode}) - {topic}")
        choice = self.get_user_input("🔍 Enter session number for details (or Enter to skip)")
        if choice.isdigit() and 0 < int(choice) <= len(sessions):
            summary = await self.agents.get_session_summary(sessions[int(choice) - 1].session_id)
            self.show_message(json.dumps(summary, indent=2, default=str))

    async def _handle_continue_conversation(self):
        user_id = str(self.current_user_id or "1")
        sessions = self.backend.get_user_sessions(user_id)
        if not sessions:
            self.show_message("❌ No sessions found.", "WARNING")
            return
        for i, s in enumerate(sessions[:5], 1):
            self.show_message(f"  {i}. {s.session_id[:20]}... ({s.mode})")
        num = self.get_user_input("\nEnter session number")
        if num.isdigit() and 0 < int(num) <= len(sessions):
            sid = sessions[int(num) - 1].session_id
            while True:
                msg = self.get_user_input("👤 You")
                if msg.lower() in ["quit", "exit", "done"]:
                    break
                if not msg:
                    continue
                res = await self.agents.continue_conversation(sid, msg)
                history = res.get("conversation_history", [])
                if history:
                    self.show_message(f"🤖 Agent: {history[-1]['message']}")

    async def run_mode_teaching(self):
        user_id = str(self.current_user_id or "1")
        self.show_section("📚 MODE 3: Teaching Layer")
        sessions = [s for s in await self.agents.list_teaching_sessions() if s.get("user_id", "").lower() == user_id.lower()]
        if not sessions:
            self.show_message("❌ No sessions with learning plans found.")
            return
        for i, s in enumerate(sessions, 1):
            self.show_message(f"{i}. {s.get('main_topic', 'Unknown')} ({s['session_id'][:20]}...)")
        c = self.get_user_input("\n🔍 Select session number")
        if not c.isdigit() or not (0 < int(c) <= len(sessions)):
            return
        res = await self.agents.generate_course(sessions[int(c) - 1]["session_id"])
        self.show_message(f"\n✅ Generated {res.get('total_lessons', 0)} lessons (stored in FILES container).")

    async def run_mode_assignment(self):
        user_id = str(self.current_user_id or "1")
        self.show_section("📝 MODE 4: Assignment Layer")
        all_sessions = await self.agents.list_teaching_sessions()
        available = [s for s in all_sessions if (self.backend.get_manifest(s["session_id"]) or {}).get("watch_order")]
        if not available:
            self.show_message("❌ No completed courses found.")
            return
        for i, s in enumerate(available, 1):
            self.show_message(f"{i}. {s.get('main_topic', 'Unknown')}")
        c = self.get_user_input("\n🔍 Select course")
        if not c.isdigit() or not (0 < int(c) <= len(available)):
            return
        assignment = await self.agents.generate_assignment(available[int(c) - 1]["session_id"], user_id)
        if "error" in assignment:
            self.show_message(f"❌ {assignment['error']}")
            return
        answers = {}
        for i, q in enumerate(assignment.get("questions", {}).get("mcq", []), 1):
            self.show_message(f"\n{i}. {q.get('question')}")
            for j, opt in enumerate(q.get("options", [])):
                self.show_message(f"   {chr(65 + j)}. {opt}")
            ans = self.get_user_input("Your answer").upper()
            if ans:
                answers[q.get("id", f"mcq_{i}")] = ord(ans[0]) - 65
        for i, q in enumerate(assignment.get("questions", {}).get("written", []), 1):
            self.show_message(f"\n{i}. {q.get('question')}")
            ans = self.get_user_input("Answer (or 'skip')")
            answers[q.get("id", f"written_{i}")] = "" if ans.lower() == "skip" else ans
        res = await self.agents.evaluate_assignment(assignment["assignment_id"], answers, user_id)
        total = res.get("scores", {}).get("total", {})
        self.show_message(f"\n📌 Score: {total.get('percentage', 0)}% ({total.get('grade', 'N/A')})")
        await self.agents.save_progress_summary(user_id)

    async def run_mode_mentoring(self):
        user_id = str(self.current_user_id or "1")
        self.show_section("🧠 MODE: Mentoring Layer")
        mode_choice = self.get_user_input("1. Session Mode  2. Full Mode")
        if mode_choice not in ["1", "2"]:
            return
        mode = "session" if mode_choice == "1" else "full"
        session_id = None
        if mode == "session":
            sessions = await self.agents.list_teaching_sessions()
            if not sessions:
                self.show_message("❌ No courses found.")
                return
            for i, s in enumerate(sessions, 1):
                self.show_message(f"{i}. {s.get('main_topic', 'Unknown')}")
            c = self.get_user_input("Select course")
            if not c.isdigit() or not (0 < int(c) <= len(sessions)):
                return
            session_id = sessions[int(c) - 1]["session_id"]

        conv_id = None
        while True:
            msg = self.get_user_input("\n👤 You")
            if not msg:
                continue
            if msg.lower() in ["quit", "exit", "done"]:
                break
            if msg.lower() == "clear":
                conv_id = None
                continue
            res = await self.agents.mentoring_chat(user_id, msg, conv_id, session_id, mode)
            conv_id = res.get("conversation_id")
            self.show_message(f"\n🧠 Mentor: {res.get('response', '')}")

    async def run_mode_mentoring_history(self):
        user_id = str(self.current_user_id or "1")
        self.show_section("📋 MENTORING HISTORY")
        convs = await self.agents.list_mentoring_conversations(user_id)
        if not convs:
            self.show_message("No mentoring conversations found.")
            return
        for i, c in enumerate(convs, 1):
            self.show_message(f"{i}. {c.get('topic', 'Unknown')} ({c.get('mode', '').upper()}) - {c.get('message_count', 0)} msgs")

    async def run_mode_progress(self):
        user_id = str(self.current_user_id or "1")
        self.show_section("📊 PROGRESS TRACKING")
        p = await self.agents.get_user_progress(user_id)
        self.show_message(f"Total Assignments: {p.get('total_assignments', 0)} | Average: {p.get('average_score', 0)}%")
        elig = await self.agents.get_certificate_eligibility(user_id)
        self.show_message(f"Certificate: {elig.get('status', 'N/A')}")

    async def run_teaching_status(self):
        sid = self.get_user_input("📎 Enter session ID")
        if sid:
            self.show_message(json.dumps(await self.agents.get_teaching_status(sid), indent=2))

    async def run_model_info(self):
        self.show_section("🤖 LLM PROVIDER INFO")
        info = await self.agents.get_model_info()
        self.show_message(f"\n📌 Active Model: {info.get('current_model')} ({info.get('primary_provider', 'nvidia').upper()})")
        self.show_message(f"🛡️ Backup Provider: {info.get('backup_provider', 'groq').upper()} ({info.get('backup_model')})")
        self.show_message(f"🔑 NVIDIA NIM Key Configured: {info.get('nvidia_configured')}")
        self.show_message(f"🔑 GroqCloud Key Configured: {info.get('groq_configured')}")

    async def run_mode_change_model(self):
        self.show_section("🤖 CHANGE MODEL")
        info = await self.agents.get_model_info()
        models = info.get("available_models", [])
        for i, m in enumerate(models, 1):
            marker = "▶ " if m["name"] == info.get("current_model") else "  "
            self.show_message(f"{marker}{i}. [{m.get('provider', '').upper()}] {m['name']} - {m.get('description', '')}")
        c = self.get_user_input("\n🔍 Enter model number (or Enter to cancel)")
        if c.isdigit() and 0 < int(c) <= len(models):
            selected = models[int(c) - 1]["name"]
            res = await self.agents.select_model(selected)
            if res.get("status") == "updated":
                self.model = selected
                self.show_message(f"✅ Model changed to: {selected} (saved in Vault)")

    async def run(self):
        if not self.display_login():
            return
        self.display_banner()
        while True:
            menu_options = [
                {"category": "Discovery", "num": "1", "name": "Goal-Based Learning"},
                {"category": "Discovery", "num": "2", "name": "Reference-Based Learning"},
                {"category": "Creation", "num": "3", "name": "Teaching Layer", "desc": "Generate Course"},
                {"category": "Creation", "num": "4", "name": "Assignment Layer", "desc": "Take Assignment"},
                {"category": "Guidance", "num": "5", "name": "Mentoring Layer", "desc": "Chat with AI Mentor"},
                {"category": "Guidance", "num": "6", "name": "Mentoring History"},
                {"category": "Progress", "num": "7", "name": "View Progress"},
                {"category": "Progress", "num": "8", "name": "View Stats"},
                {"category": "Progress", "num": "9", "name": "View Sessions"},
                {"category": "Progress", "num": "10", "name": "Continue Conversation"},
                {"category": "System", "num": "11", "name": "Teaching Status"},
                {"category": "System", "num": "12", "name": "Model Info"},
                {"category": "System", "num": "13", "name": "Change Model"},
                {"category": "System", "num": "14", "name": "Exit"},
            ]
            self.show_menu(menu_options, "Jinvexa Learning Platform")
            try:
                choice = self.get_user_input("\n  ▶  Enter choice (1-14)")
            except (EOFError, KeyboardInterrupt):
                break

            handlers = {
                "1": self.run_mode_1_goal,
                "2": self.run_mode_2_reference,
                "3": self.run_mode_teaching,
                "4": self.run_mode_assignment,
                "5": self.run_mode_mentoring,
                "6": self.run_mode_mentoring_history,
                "7": self.run_mode_progress,
                "8": self.run_show_stats,
                "9": self.run_view_sessions,
                "10": self._handle_continue_conversation,
                "11": self.run_teaching_status,
                "12": self.run_model_info,
                "13": self.run_mode_change_model,
            }
            if choice == "14":
                self.show_message("\n  ✦ Thank you for using Jinvexa!")
                break
            elif choice in handlers:
                await handlers[choice]()
            else:
                self.show_message("  ✘ Invalid choice.", "WARNING")


async def main():
    await JinvexaApp().run()


if __name__ == "__main__":
    asyncio.run(main())
