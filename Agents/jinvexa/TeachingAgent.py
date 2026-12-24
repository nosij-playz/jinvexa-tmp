# D:\Jinvexa\Agents\TeachingAgent.py

import json
import os
import re
from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime
from pathlib import Path
import asyncio
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

try:
    from Connectors.tts import TextToSpeech
except Exception:
    TextToSpeech = None

from Agents.jinvexa.BaseAgent import BaseAgent


class TeachingAgent(BaseAgent):
    """
    Teaching Layer - Generates detailed lessons with multithreading.
    Outputs structured lessons with JSON manifest for watch order.
    """
    
    def __init__(
        self,
        llm_client: Any,
        memory_handler: Any,
        config: Optional[Dict] = None,
        tts: Optional[Any] = None,
        video_generator: Optional[Any] = None,
    ):
        super().__init__("TeachingAgent", llm_client)
        
        self.llm_client = llm_client
        self.memory = memory_handler
        self.config = config or {}
        self.tts = tts or (TextToSpeech() if TextToSpeech else None)
        self.video_generator = video_generator
        
        # Main output directory
        self.learn_files_dir = Path("/tmp/jinvexa_cache")
        self.lessons_dir = self.learn_files_dir / "lessons"
        self.audio_dir = self.learn_files_dir / "audio"
        self.manifest_dir = self.learn_files_dir / "manifests"
        
        # Create all directories
        self.learn_files_dir.mkdir(parents=True, exist_ok=True)
        self.lessons_dir.mkdir(parents=True, exist_ok=True)
        self.audio_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_dir.mkdir(parents=True, exist_ok=True)
        
        # Thread pool for parallel processing
        self.executor = ThreadPoolExecutor(max_workers=5)
        
        # Track generated content
        self.generated_content: Dict[str, Dict] = {}
        self._lock = threading.Lock()
    
    # ==================== IMPLEMENT ABSTRACT METHOD ====================
    
    async def process(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Process input data - required by BaseAgent.
        """
        action = input_data.get("action", "list_sessions")
        
        if action == "generate_course":
            session_id = input_data.get("session_id")
            if not session_id:
                return {"error": "session_id is required"}
            return await self.generate_course_from_session(session_id)
        
        elif action == "list_sessions":
            sessions = self.list_available_sessions()
            return {"sessions": sessions, "count": len(sessions)}
        
        elif action == "get_status":
            session_id = input_data.get("session_id")
            if not session_id:
                return {"error": "session_id is required"}
            return self.get_course_status(session_id)
        
        return {"error": f"Unknown action: {action}"}
    
    # ==================== MAIN ENTRY POINTS ====================
    
    def list_available_sessions(self) -> List[Dict]:
        """List all sessions that have learning plans"""
        if self.memory:
            return self.memory.list_sessions_with_plans()
        return []
    
    async def generate_course_from_session(
        self,
        session_id: str,
        max_phases: int = 5,
        max_lessons: int = 0,
        target_weeks: int = 4,
    ) -> Dict[str, Any]:
        """
        Generate a complete, balanced course (text / audio / video) scaled to target_weeks.
        - Male voice (Andrew): deep, advanced, architectural, optimization, security, concurrency topics.
        - Female voice (Ava): simple, basic, introductory, overview, and medium topics.
        """
        weeks = max(1, min(16, int(target_weeks or 4)))
        if max_lessons <= 0:
            if weeks <= 2:
                max_lessons = 6
            elif weeks <= 4:
                max_lessons = 8
            elif weeks <= 8:
                max_lessons = 12
            else:
                max_lessons = 16
        # Get session data
        self.log_reasoning("Starting course generation...", f"Loading session: {session_id[:20]}... ({weeks}w plan, up to {max_lessons} lessons)", "thinking")
        session_data = self._get_session_data(session_id)
        if not session_data:
            return {"error": f"Session {session_id} not found or has no learning plan"}
        
        learning_plan = session_data.get("learning_plan", {})
        if isinstance(learning_plan, str):
            try:
                learning_plan = json.loads(learning_plan)
            except:
                return {"error": "Invalid learning plan format"}
        
        main_topic = learning_plan.get("main_topic", "Untitled Course")
        roadmap = learning_plan.get("roadmap", [])
        
        if not roadmap:
            return {"error": "No roadmap found in learning plan"}

        # Keep course generation focused and reliable within HTTP & free-tier budgets
        if max_phases > 0 and len(roadmap) > max_phases:
            roadmap = roadmap[:max_phases]
        
        self.log_reasoning("Session loaded", f"Course: {main_topic} with {len(roadmap)} phases (capped max_lessons={max_lessons})", "success")
        
        # Get user profile
        user_profile = None
        if self.memory:
            user_profile = self.memory.load_profile(session_data.get("user_id", ""))
        
        # First, let LLM decide the format for each topic
        self.log_reasoning("AI deciding formats...", "Analyzing each topic to choose best format (text/audio)", "thinking")
        format_decisions = await self._decide_formats(roadmap, main_topic, user_profile)
        self.log_reasoning("Format decisions made", f"{len(format_decisions)} topics analyzed", "success")
        
        # Prepare lesson tasks (capped by max_lessons)
        lesson_tasks = []
        lesson_counter = 0
        
        for phase in roadmap:
            if max_lessons > 0 and lesson_counter >= max_lessons:
                break
            phase_number = phase.get("phase_number", 0)
            phase_title = phase.get("title", f"Phase {phase_number}")
            topics = phase.get("topics", [])
            
            for topic in topics:
                if max_lessons > 0 and lesson_counter >= max_lessons:
                    break
                if not topic or topic.strip() == "":
                    continue
                
                lesson_counter += 1
                format_decision = self._get_format_for_topic(format_decisions, topic, phase_title)
                
                lesson_tasks.append({
                    "lesson_id": lesson_counter,
                    "topic": topic,
                    "phase_number": phase_number,
                    "phase_title": phase_title,
                    "main_topic": main_topic,
                    "output_format": format_decision.get("output_format", "text"),
                    "gender": format_decision.get("gender", "female"),
                    "reason": format_decision.get("reason", ""),
                    "user_profile": user_profile,
                    "session_id": session_id
                })
        
        # Build an intelligent, balanced format mix (video ~25%, audio ~35%, text ~40%)
        # and assign Andrew (male) for deep/advanced topics, Ava (female) for basic/medium.
        total_tasks = len(lesson_tasks)
        target_video = max(1, round(total_tasks * 0.25)) if self.video_generator and total_tasks >= 2 else 0
        target_audio = max(1, round(total_tasks * 0.35)) if total_tasks >= 2 else 0

        deep_keywords = (
            "advanced", "architecture", "system design", "concurrency", "async",
            "optimization", "performance", "security", "cryptography", "distributed",
            "scaling", "internals", "deep", "expert", "master", "production",
            "kernel", "memory", "profiling", "consensus", "replication", "compiler",
        )
        visual_keywords = (
            "architecture", "workflow", "lifecycle", "pipeline", "diagram", "network",
            "loop", "flow", "visual", "deployment", "cluster", "overview", "introduction",
            "how it works", "mental model", "design",
        )
        text_keywords = (
            "syntax", "reference", "checklist", "api", "sql", "code", "implementation",
            "configuration", "commands", "cli", "testing", "exercise", "hands-on",
            "comparison", "matrix", "best practices", "pitfalls", "debugging",
        )

        # Assign voice strictly by depth: Andrew (male) = deep/advanced; Ava (female) = simple/medium
        for idx, t in enumerate(lesson_tasks):
            blob = f"{t['topic']} {t['phase_title']}".lower()
            is_deep = any(k in blob for k in deep_keywords) or t["phase_number"] >= 4
            t["gender"] = "male" if is_deep else "female"

        # Assign formats intelligently to hit the planned balance
        scored_video = []
        scored_audio = []
        for idx, t in enumerate(lesson_tasks):
            blob = f"{t['topic']} {t['phase_title']}".lower()
            v_score = sum(2 for k in visual_keywords if k in blob) - sum(1 for k in text_keywords if k in blob)
            if idx == 0:
                v_score += 2  # Kick off with an engaging visual chapter
            scored_video.append((v_score, idx))
            a_score = (0 if any(k in blob for k in text_keywords) else 2) + (1 if t["output_format"] == "audio" else 0)
            scored_audio.append((a_score, idx))

        video_idxs = {idx for _, idx in sorted(scored_video, key=lambda x: (-x[0], x[1]))[:target_video]}
        remaining_for_audio = [x for x in sorted(scored_audio, key=lambda x: (-x[0], x[1])) if x[1] not in video_idxs]
        audio_idxs = {idx for _, idx in remaining_for_audio[:target_audio]}

        for idx, t in enumerate(lesson_tasks):
            if idx in video_idxs:
                t["output_format"] = "video"
                t["reason"] = "Visual/conceptual chapter delivered as narrated video with captions"
            elif idx in audio_idxs:
                t["output_format"] = "audio"
                t["reason"] = f"Narrated audio lesson ({'Andrew' if t['gender'] == 'male' else 'Ava'}) suited for conceptual focus"
            else:
                t["output_format"] = "text"
                t["reason"] = "Structured reading lesson suited for self-paced study and reference"

        v_cnt = len(video_idxs)
        a_cnt = len(audio_idxs)
        t_cnt = total_tasks - v_cnt - a_cnt
        print(f"\n🚀 Planned {weeks}w course ({total_tasks} lessons): {v_cnt} video, {a_cnt} audio, {t_cnt} text (concurrency=4)")

        # Generate lessons with bounded concurrency to respect free-tier LLM & TTS limits
        sem = asyncio.Semaphore(4)

        async def _bounded_generate(task: Dict) -> Dict:
            async with sem:
                return await self._generate_lesson_async(task)

        self.log_reasoning("Generating lessons...", f"Generating {len(lesson_tasks)} lessons with concurrency=4", "thinking")
        print(f"\n🚀 Generating {len(lesson_tasks)} lessons (concurrency=4)...")
        
        results = await asyncio.gather(*[
            _bounded_generate(task) for task in lesson_tasks
        ])
        
        # Collect results
        course_content = {
            "session_id": session_id,
            "main_topic": main_topic,
            "generated_at": datetime.now().isoformat(),
            "phases": [],
            "total_lessons": 0,
            "format_decisions": format_decisions,
            "manifest": []
        }
        
        # Group results by phase
        phases_dict = {}
        for result in results:
            if result and result.get("success"):
                phase_key = f"{result['phase_number']}_{result['phase_title']}"
                if phase_key not in phases_dict:
                    phases_dict[phase_key] = {
                        "phase_number": result["phase_number"],
                        "phase_title": result["phase_title"],
                        "topics": [],
                        "lessons": []
                    }
                
                phases_dict[phase_key]["topics"].append(result["topic"])
                phases_dict[phase_key]["lessons"].append(result)
                course_content["total_lessons"] += 1
        
        # Add to course content
        for phase_key, phase_data in sorted(phases_dict.items()):
            course_content["phases"].append(phase_data)
        
        # Build manifest with proper watch order
        manifest = self._build_manifest(course_content)
        course_content["manifest"] = manifest
        
        self.log_reasoning("Course generation complete", f"Generated {course_content['total_lessons']} lessons across {len(course_content['phases'])} phases", "success")
        
        # Save manifest
        self._save_manifest(session_id, manifest, main_topic)
        
        # Save course metadata
        self._save_course_metadata(session_id, course_content)
        
        return course_content
    
    async def _generate_lesson_async(self, task: Dict) -> Dict:
        """
        Generate a single lesson with multithreading support.
        """
        try:
            # Run LLM generation in thread pool
            loop = asyncio.get_event_loop()
            
            # Generate lesson text using LLM (in thread pool)
            lesson_text = await loop.run_in_executor(
                self.executor,
                self._generate_lesson_text_sync,
                task
            )
            
            if not lesson_text:
                return {"success": False, "error": "Failed to generate text"}
            
            # Generate audio if needed (directly await async method)
            audio_file = None
            if task["output_format"] == "audio":
                audio_file = await self._generate_audio_async(
                    task["session_id"],
                    task["topic"],
                    lesson_text,
                    task["gender"]
                )
            
            # Save text lesson (in thread pool)
            text_file = await loop.run_in_executor(
                self.executor,
                self._save_text_lesson_sync,
                task["session_id"],
                task["topic"],
                task["phase_title"],
                lesson_text
            )

            video_file = None
            captions_file = None
            poster_file = None
            video_duration = None
            audio_duration = None
            video_status = "skipped"
            if self.video_generator and task["output_format"] == "video":
                try:
                    video_result = await self.video_generator.render_chapter(
                        session_id=task["session_id"],
                        topic=task["topic"],
                        course_title=task["main_topic"],
                        lesson_text=lesson_text,
                        gender=task.get("gender") or "female",
                        audio_file=audio_file,
                    )
                    video_file = video_result.get("video_file")
                    captions_file = video_result.get("captions_file")
                    poster_file = video_result.get("poster_file")
                    video_duration = video_result.get("duration_seconds")
                    audio_duration = video_result.get("audio_duration_seconds")
                    audio_file = video_result.get("audio_file") or audio_file
                    video_status = "ready" if video_file else "failed"
                except Exception as exc:
                    video_status = "failed"
                    print(f"Video generation failed for '{task['topic']}': {exc}")
            elif not self.video_generator:
                video_status = "not_configured"
            
            result = {
                "success": True,
                "lesson_id": task["lesson_id"],
                "topic": task["topic"],
                "phase_number": task["phase_number"],
                "phase_title": task["phase_title"],
                "output_format": task["output_format"],
                "gender": task["gender"],
                "reason": task["reason"],
                "text_file": text_file,
                "audio_file": audio_file,
                "video_file": video_file,
                "captions_file": captions_file,
                "poster_file": poster_file,
                "video_duration_seconds": video_duration,
                "audio_duration_seconds": audio_duration,
                "video_status": video_status,
                "lesson_text": lesson_text[:500] + "..." if len(lesson_text) > 500 else lesson_text
            }
            
            print(f"✅ Lesson {task['lesson_id']}/{task['phase_title']}: {task['topic']} ({task['output_format']})")
            return result
            
        except Exception as e:
            print(f"❌ Error generating lesson for '{task.get('topic', 'Unknown')}': {e}")
            return {"success": False, "error": str(e), "topic": task.get("topic", "Unknown")}
    
    def _generate_lesson_text_sync(self, task: Dict) -> str:
        """
        Synchronous version of lesson text generation (for thread pool).
        """
        topic = task["topic"]
        phase_title = task["phase_title"]
        main_topic = task["main_topic"]
        user_profile = task.get("user_profile")
        output_format = task.get("output_format", "text")
        
        user_level = "beginner"
        if user_profile:
            user_level = user_profile.preferred_depth or "beginner"
        
        tone = "conversational and warm" if output_format == "audio" else "clear and structured"
        
        # Generate prompt
        prompt = f"""
You are an expert teacher creating a detailed, engaging lesson.

Course: {main_topic}
Phase: {phase_title}
Topic: {topic}
Learner Level: {user_level}
Tone: {tone}

Create a comprehensive lesson that includes:
1. **Introduction** - Hook the learner, explain why this topic matters
2. **Core Concepts** - Clear explanations with simple analogies
3. **Practical Examples** - Real-world applications
4. **Key Takeaways** - Summary of important points
5. **Practice Exercise** - Simple exercise to reinforce learning
6. **Next Steps** - What to learn next

Length requirement: write at least 350 spoken words so the narrated chapter naturally reaches the 2 minute 30 second minimum. Use relevant explanation, examples, and a brief review; do not repeat the same paragraph to meet the length.

Format with markdown headers.

Lesson:
"""
        
        try:
            # Run LLM completion (this is synchronous in this context)
            import asyncio
            response = asyncio.run(self.llm_client.complete(prompt))
            return response.strip()
        except Exception as e:
            print(f"❌ LLM error for '{topic}': {e}")
            return self._create_fallback_lesson(topic, main_topic, user_level)
    
    async def _generate_audio_async(self, session_id: str, topic: str, lesson_text: str, gender: str) -> Optional[str]:
        """
        Async audio generation (runs directly on the event loop).
        """
        try:
            clean_text = self._clean_text_for_tts(lesson_text)
            if not clean_text or len(clean_text.strip()) < 10:
                print(f"⚠️ TTS skipped for '{topic}': text too short after cleaning")
                return None

            safe_topic = re.sub(r'[^\w\s-]', '', topic).strip().replace(' ', '_')
            safe_topic = re.sub(r'[-\s]+', '_', safe_topic)
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            audio_filename = f"{session_id}_{timestamp}_{safe_topic}_{gender}.mp3"
            audio_filepath = self.audio_dir / audio_filename

            result_path = await self.tts.speak_async(
                txt=clean_text[:5000],
                gender=gender,
                output=str(audio_filepath)
            )

            if getattr(self.tts, "is_remote", False):
                if not result_path:
                    print(f"❌ TTS error for '{topic}': remote TTS returned empty path")
                    return None
                self._save_audio_metadata(session_id, topic, str(result_path), gender)
                print(f"🎧 Audio generated: {audio_filename}")
                return str(result_path)

            # Verify local file was created
            if not audio_filepath.exists() or audio_filepath.stat().st_size == 0:
                print(f"❌ TTS error for '{topic}': output file is empty")
                return None

            self._save_audio_metadata(session_id, topic, str(audio_filepath), gender)
            print(f"🎧 Audio generated: {audio_filename}")
            return str(audio_filepath)

        except Exception as e:
            print(f"❌ TTS error for '{topic}': {type(e).__name__}: {e}")
            return None

    def _generate_audio_sync(self, session_id: str, topic: str, lesson_text: str, gender: str) -> Optional[str]:
        """
        Synchronous audio generation (for thread pool).
        """
        try:
            clean_text = self._clean_text_for_tts(lesson_text)
            
            safe_topic = re.sub(r'[^\w\s-]', '', topic).strip().replace(' ', '_')
            safe_topic = re.sub(r'[-\s]+', '_', safe_topic)
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            audio_filename = f"{session_id}_{timestamp}_{safe_topic}_{gender}.mp3"
            audio_filepath = self.audio_dir / audio_filename
        
            self.tts.speak(
                txt=clean_text[:5000],
                gender=gender,
                output=str(audio_filepath)
            )
            
            self._save_audio_metadata(session_id, topic, str(audio_filepath), gender)
            return str(audio_filepath)
            
        except Exception as e:
            print(f"❌ TTS error for '{topic}': {type(e).__name__}: {e}")
            return None
    
    def _save_text_lesson_sync(self, session_id: str, topic: str, phase_title: str, lesson_text: str) -> str:
        """
        Synchronous text lesson saving (for thread pool).
        Delegates to MemoryHandler.
        """
        return self.memory.save_lesson(session_id, topic, phase_title, lesson_text)
    
    def _build_manifest(self, course_content: Dict) -> List[Dict]:
        """
        Build a JSON manifest with watch order and content type.
        """
        manifest = []
        lesson_counter = 0
        
        for phase in course_content.get("phases", []):
            for lesson in phase.get("lessons", []):
                lesson_counter += 1
                
                # Determine content type (strictly video, audio, or text)
                output_format = lesson.get("output_format", "text")
                if output_format == "video" and lesson.get("video_file"):
                    content_type = "video"
                    file_path = lesson.get("video_file", "")
                elif output_format == "audio" and lesson.get("audio_file"):
                    content_type = "audio"
                    file_path = lesson.get("audio_file", "")
                else:
                    content_type = "text"
                    file_path = lesson.get("text_file", "")
                
                manifest.append({
                    "order": lesson_counter,
                    "phase": lesson.get("phase_title", ""),
                    "phase_number": lesson.get("phase_number", 0),
                    "topic": lesson.get("topic", ""),
                    "content_type": content_type,
                    "gender": lesson.get("gender", ""),
                    "file_path": file_path,
                    "text_file": lesson.get("text_file", ""),
                    "audio_file": lesson.get("audio_file", ""),
                    "video_file": lesson.get("video_file", ""),
                    "captions_file": lesson.get("captions_file", ""),
                    "poster_file": lesson.get("poster_file", ""),
                    "video_duration_seconds": lesson.get("video_duration_seconds"),
                    "audio_duration_seconds": lesson.get("audio_duration_seconds"),
                    "video_status": lesson.get("video_status", "not_configured"),
                    "format_reason": lesson.get("reason", "")
                })
        
        return manifest
    
    def _save_manifest(self, session_id: str, manifest: List[Dict], main_topic: str):
        """
        Save the manifest JSON file.
        Delegates to MemoryHandler.
        """
        self.memory.save_manifest(session_id, manifest, main_topic)
    
    # ==================== FORMAT DECISION METHODS ====================
    
    async def _decide_formats(
        self,
        roadmap: List[Dict],
        main_topic: str,
        user_profile: Optional[Any] = None
    ) -> List[Dict]:
        """Use LLM to decide the best format for each topic."""
        topic_list = []
        for phase in roadmap:
            phase_title = phase.get("title", "Phase")
            for topic in phase.get("topics", []):
                if topic and topic.strip():
                    topic_list.append({
                        "phase": phase_title,
                        "topic": topic
                    })
        
        if not topic_list:
            return []
        
        user_level = "beginner"
        user_goals = ""
        if user_profile:
            user_level = user_profile.preferred_depth or "beginner"
            if user_profile.goals:
                user_goals = f"\nUser goals: {', '.join(user_profile.goals)}"
        
        prompt = f"""
You are an expert educational content strategist. For each topic in this course, decide the BEST delivery format.

Course: {main_topic}
User Level: {user_level}{user_goals}

For each topic, choose ONE of these formats:
- "text" - Best for reference material, code-heavy content
- "female_voice" - Best for warm, engaging explanations, beginner-friendly topics, core concepts (generates reading + Edge-TTS MP3 audio)
- "male_voice" - Best for technical walkthroughs, architecture, or advanced topics (generates reading + Edge-TTS MP3 audio)

IMPORTANT: Include a balanced Coursera-style mix — approximately HALF of the topics should use "female_voice" or "male_voice" so the learner gets narrated audio lessons alongside readings.

Topics:
{json.dumps(topic_list, indent=2)}

Return a JSON array where each object has:
- topic: the topic name
- phase: the phase title
- output_format: "text", "female_voice", or "male_voice"
- reason: brief explanation of why this format is best
"""
        
        decisions: List[Dict] = []
        try:
            response = await self.llm_client.complete(prompt)
            json_match = re.search(r'\[.*\]', response, re.DOTALL)
            if json_match:
                parsed = json.loads(json_match.group())
                if isinstance(parsed, list) and len(parsed) > 0:
                    decisions = parsed
        except Exception as e:
            self.logger.error(f"Format decision LLM error: {e}")

        if not decisions:
            decisions = self._fallback_format_decisions(topic_list)

        # Guarantee every course has real Edge-TTS .mp3 audio lessons (never 100% text-only)
        audio_count = sum(
            1 for d in decisions if d.get("output_format") in ("female_voice", "male_voice")
        )
        if audio_count == 0 and decisions:
            for idx, d in enumerate(decisions):
                if idx % 2 == 0:
                    d["output_format"] = "female_voice" if (idx // 2) % 2 == 0 else "male_voice"
                    d["reason"] = "Paired with Edge-TTS audio narration for multi-modal learning"

        return decisions
    
    def _fallback_format_decisions(self, topic_list: List[Dict]) -> List[Dict]:
        """Fallback format decisions based on topic characteristics."""
        decisions = []
        
        text_keywords = ["algorithm", "structure", "code", "syntax", "implementation", "architecture", "design pattern", "framework", "library", "api", "database", "sql", "nosql", "security", "performance", "optimization", "memory", "concurrency", "threading"]
        female_keywords = ["introduction", "overview", "basics", "fundamental", "concept", "idea", "principle", "beginner", "welcome", "getting started", "thought", "why", "what is", "explanation", "simple", "easy"]
        male_keywords = ["advanced", "professional", "technical", "deep", "complex", "expert", "master", "production", "enterprise", "scaling", "architecture", "system design", "optimization", "performance"]
        
        for item in topic_list:
            topic = item.get("topic", "").lower()
            phase = item.get("phase", "").lower()
            
            if any(kw in topic for kw in text_keywords):
                output_format = "text"
                reason = "Technical/reference content best for self-paced reading"
            elif any(kw in topic for kw in male_keywords):
                output_format = "male_voice"
                reason = "Advanced/technical topic benefits from professional narration"
            elif any(kw in topic for kw in female_keywords):
                output_format = "female_voice"
                reason = "Introductory/conceptual topic benefits from warm audio guidance"
            else:
                if "beginner" in phase or "foundation" in phase:
                    output_format = "female_voice"
                    reason = "Foundation topic suited for warm audio explanation"
                elif "advanced" in phase or "capstone" in phase:
                    output_format = "male_voice"
                    reason = "Advanced topic suited for professional narration"
                else:
                    output_format = "text"
                    reason = "Balanced content suitable for self-paced reading"
            
            decisions.append({
                "topic": item.get("topic"),
                "phase": item.get("phase"),
                "output_format": output_format,
                "reason": reason
            })
        
        return decisions
    
    def _get_format_for_topic(
        self,
        format_decisions: List[Dict],
        topic: str,
        phase_title: str
    ) -> Dict:
        """Get format decision for a specific topic.
        
        Uses fuzzy phase matching because the LLM may shorten phase titles
        (e.g. returns 'Fundamentals' instead of the full descriptive title).
        """
        for decision in format_decisions:
            if decision.get("topic") == topic:
                # Fuzzy phase match: LLM may shorten phase titles
                decision_phase = decision.get("phase", "")
                if decision_phase in phase_title or phase_title in decision_phase:
                    output_format = decision.get("output_format", "text")
                    if output_format == "female_voice":
                        return {"output_format": "audio", "gender": "female", "reason": decision.get("reason", "")}
                    elif output_format == "male_voice":
                        return {"output_format": "audio", "gender": "male", "reason": decision.get("reason", "")}
                    else:
                        return {"output_format": "text", "gender": None, "reason": decision.get("reason", "")}
        
        return {"output_format": "text", "gender": None, "reason": "Default format"}
    
    # ==================== UTILITY METHODS ====================
    
    def _clean_text_for_tts(self, text: str) -> str:
        """Convert Markdown lesson text into natural, pause-aware spoken prose for TTS."""
        if not text:
            return ""
        out = text.replace("\r\n", "\n").replace("\r", "\n")
        out = re.sub(r"```[\s\S]*?```", "\n\n", out)
        out = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", out)
        out = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", out)
        out = re.sub(r"<[^>]+>", " ", out)
        lines: List[str] = []
        for raw_line in out.split("\n"):
            line = raw_line.strip()
            if not line or re.match(r"^([-*_])\1{2,}\s*$", line):
                lines.append("")
                continue
            if re.match(r"^\|?[\s:|-]*-{2,}[\s:|-]*\|?$", line) and set(line) <= set("|-: "):
                continue
            if line.startswith("|") and line.endswith("|") and line.count("|") >= 2:
                cells = [c.strip() for c in line.strip("|").split("|") if c.strip()]
                if cells:
                    row_txt = ", ".join(cells)
                    lines.append(row_txt if row_txt[-1] in ".!?:" else row_txt + ".")
                continue
            h_match = re.match(r"^#{1,6}\s+(.+?)\s*#*\s*$", line)
            if h_match:
                head = h_match.group(1).strip()
                if head and head[-1] not in ".!?:":
                    head += "."
                lines.extend(["", head, ""])
                continue
            line = re.sub(r"^>+\s*", "", line)
            lm = re.match(r"^(?:[-*+]|\d+[.)])\s+(.+)$", line)
            if lm:
                item = lm.group(1).strip()
                lines.append(item if item[-1] in ".!?;:" else item + ".")
                continue
            lines.append(line)
        out = "\n".join(lines)
        out = re.sub(r"`([^`]+)`", r"\1", out)
        out = re.sub(r"[#*`|~]+", " ", out)
        out = re.sub(r"(?<!\w)_+|_+(?!\w)", "", out)
        out = re.sub(r"[ \t]+", " ", out)
        out = re.sub(r" *\n *", "\n", out)
        out = re.sub(r"\n{3,}", "\n\n", out)
        return out.strip()[:5000]
    
    def _create_fallback_lesson(self, topic: str, main_topic: str, level: str) -> str:
        """Create fallback lesson."""
        return f"""
# {topic}

## Introduction
Welcome to this lesson on **{topic}** as part of **{main_topic}**.

This lesson is designed for a {level} level learner.

## Core Concepts
Understanding {topic} is essential for mastering {main_topic}.

### Key Points
- {topic} is a fundamental concept
- It builds on previous knowledge
- Practice is essential

## Practice Exercise
1. Research one example of {topic}
2. Write down what you learned
3. Apply to a small project

## Next Steps
Continue to the next lesson.
"""
    
    def _save_audio_metadata(self, session_id: str, topic: str, audio_file: str, gender: str):
        """Save audio metadata. Delegates to MemoryHandler."""
        self.memory.save_audio_metadata(session_id, topic, audio_file, gender)
    
    def _save_course_metadata(self, session_id: str, course_content: Dict):
        """Save course metadata (and fetch royalty-free cover image into FILES during generation)."""
        self.memory.save_course_metadata(session_id, course_content)
        cover_image = ""
        try:
            import requests
            r = requests.post(
                "http://connectors:8002/jinvexa/images/fetch",
                json={
                    "topic": course_content.get("main_topic", "Learning Course"),
                    "filename": f"cover_{session_id}",
                },
                timeout=20,
            )
            if r.status_code == 200:
                cover_image = r.json().get("file_path", "")
        except Exception as exc:
            self.logger.warning("Cover image fetch skipped for %s: %s", session_id, exc)
        
        if self.memory:
            session = self.memory.get_session(session_id)
            if session:
                if not session.metadata:
                    session.metadata = {}
                session.metadata["course_generated"] = True
                if cover_image:
                    session.metadata["cover_image"] = cover_image
                session.metadata["course_generated_at"] = datetime.now().isoformat()
                session.metadata["total_lessons"] = course_content.get("total_lessons", 0)
                session.metadata["manifest"] = course_content.get("manifest", [])
                self.memory.update_session(session)
    
    def _get_session_data(self, session_id: str) -> Optional[Dict]:
        """Get session data from memory."""
        if not self.memory:
            return None
        
        session = self.memory.get_session(session_id)
        if not session:
            return None
        
        learning_plan = session.learning_plan
        if isinstance(learning_plan, str):
            try:
                learning_plan = json.loads(learning_plan)
            except:
                learning_plan = None
        
        if not learning_plan:
            return None
        
        return {
            "session_id": session_id,
            "user_id": session.user_id,
            "learning_plan": learning_plan
        }
    
    def get_course_status(self, session_id: str) -> Dict:
        """Get course status."""
        return self.memory.get_manifest(session_id) if self.memory else {"error": "No course found for this session"}
    
    def get_lesson_content(self, lesson_file: str) -> Optional[str]:
        """Get lesson content. Delegates to MemoryHandler."""
        return self.memory.get_lesson_content(lesson_file) if self.memory else None
    
    def list_generated_lessons(self, session_id: str) -> List[Dict]:
        """List generated lessons. Delegates to MemoryHandler."""
        return self.memory.list_generated_lessons(session_id) if self.memory else []
    
    def __del__(self):
        """Cleanup thread pool."""
        if hasattr(self, 'executor'):
            self.executor.shutdown(wait=False)
