"""Jinvexa AI Agents router mounted at /jinvexa inside the Agents container."""

import asyncio
import json
import logging
import re
import time
import weakref
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from Agents.jinvexa.config_loader import Config
from Agents.jinvexa.models.UserProfile import UserProfile
from Agents.jinvexa.instructions import INSTRUCTIONS_DIR
from Agents.jinvexa.remote_clients import (
    RemoteMemoryHandler,
    RemoteDataExtractor,
    RemoteTTSConnector,
    RemoteVideoConnector,
)
from Agents.jinvexa.ConceptExtractionAgent import ConceptExtractionAgent
from Agents.jinvexa.DependencyAgent import DependencyAgent
from Agents.jinvexa.KnowledgeGapAgent import KnowledgeGapAgent
from Agents.jinvexa.LearningDiscoveryAgent import LearningDiscoveryAgent
from Agents.jinvexa.TeachingAgent import TeachingAgent
from Agents.jinvexa.AssignmentGeneratorAgent import AssignmentGeneratorAgent
from Agents.jinvexa.AssignmentEvaluatorAgent import AssignmentEvaluatorAgent
from Agents.jinvexa.AssignmentTrackerAgent import AssignmentTrackerAgent
from Agents.jinvexa.MentoringAgent import MentoringAgent

logger = logging.getLogger("Agents.jinvexa")


class ModelRateTracker:
    """Sliding-window (60s) free-tier RPM/TPM tracker with cooldown circuit breaker."""

    WINDOW_SECONDS = 60.0

    def __init__(self, safety_ratio: float = 0.85, default_cooldown: float = 60.0, error_cooldown: float = 30.0, max_cooldown: float = 120.0):
        self.safety_ratio = safety_ratio
        self.default_cooldown = default_cooldown
        self.error_cooldown = error_cooldown
        self.max_cooldown = max_cooldown
        self._events: Dict[str, Deque[Tuple[float, int]]] = {}
        self._cooldown_until: Dict[str, float] = {}
        self._total_requests: Dict[str, int] = {}
        self._rate_limit_hits: Dict[str, int] = {}
        self._last_error: Dict[str, str] = {}
        self._last_used_model: Optional[str] = None
        self._last_failover_reason: Optional[str] = None

    def _prune(self, model: str, now: float) -> Deque[Tuple[float, int]]:
        q = self._events.setdefault(model, deque())
        cutoff = now - self.WINDOW_SECONDS
        while q and q[0][0] < cutoff:
            q.popleft()
        return q

    def cooldown_remaining(self, model: str) -> float:
        until = self._cooldown_until.get(model, 0.0)
        return max(0.0, until - time.monotonic())

    def usage(self, model: str) -> Tuple[int, int]:
        q = self._prune(model, time.monotonic())
        rpm = len(q)
        tpm = sum(tokens for _, tokens in q)
        return rpm, tpm

    def has_headroom(self, model: str, rpm_limit: int, tpm_limit: int, estimated_tokens: int) -> bool:
        if self.cooldown_remaining(model) > 0:
            return False
        rpm, tpm = self.usage(model)
        safe_rpm = max(1, int(rpm_limit * self.safety_ratio))
        safe_tpm = max(500, int(tpm_limit * self.safety_ratio))
        return (rpm + 1) <= safe_rpm and (tpm + estimated_tokens) <= safe_tpm

    def record_success(self, model: str, tokens_used: int) -> None:
        now = time.monotonic()
        q = self._prune(model, now)
        q.append((now, max(1, tokens_used)))
        self._total_requests[model] = self._total_requests.get(model, 0) + 1
        self._last_used_model = model
        self._last_error.pop(model, None)

    def record_rate_limit(self, model: str, cooldown_seconds: Optional[float] = None, reason: str = "HTTP 429 rate limit") -> None:
        cd = cooldown_seconds if cooldown_seconds is not None else self.default_cooldown
        cd = max(5.0, min(cd, self.max_cooldown))
        self._cooldown_until[model] = time.monotonic() + cd
        self._rate_limit_hits[model] = self._rate_limit_hits.get(model, 0) + 1
        self._last_error[model] = reason
        self._last_failover_reason = f"{model}: {reason} (cooldown {int(cd)}s)"

    def record_error(self, model: str, reason: str) -> None:
        cd = max(5.0, min(self.error_cooldown, self.max_cooldown))
        self._cooldown_until[model] = time.monotonic() + cd
        self._last_error[model] = reason
        self._last_failover_reason = f"{model}: {reason} (cooldown {int(cd)}s)"

    def snapshot(self, model: str, rpm_limit: int, tpm_limit: int, configured: bool) -> Dict[str, Any]:
        rpm, tpm = self.usage(model)
        cd = round(self.cooldown_remaining(model), 1)
        if not configured:
            state = "unconfigured"
        elif cd > 0:
            state = "cooldown"
        elif rpm >= int(rpm_limit * self.safety_ratio) or tpm >= int(tpm_limit * self.safety_ratio):
            state = "throttled"
        else:
            state = "healthy"
        return {
            "state": state,
            "rpm_used": rpm,
            "rpm_limit": rpm_limit,
            "tpm_used": tpm,
            "tpm_limit": tpm_limit,
            "cooldown_remaining_s": cd,
            "total_requests": self._total_requests.get(model, 0),
            "rate_limit_hits": self._rate_limit_hits.get(model, 0),
            "last_error": self._last_error.get(model),
        }


class MultiProviderLLMClient:
    """Intelligent free-tier rate-limit router across NVIDIA NIM (primary) and GroqCloud (backup)."""

    def __init__(self, config: Config, timeout: float = 25.0, max_concurrency: int = 3):
        self.config = config
        self.model = config.get_model()
        self.timeout = timeout
        self._max_concurrency = max_concurrency
        self._semaphores: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()
        rc = config.get_routing_config()
        self.tracker = ModelRateTracker(
            safety_ratio=float(rc.get("safety_ratio", 0.85)),
            default_cooldown=float(rc.get("default_cooldown_seconds", 60)),
            error_cooldown=float(rc.get("error_cooldown_seconds", 30)),
            max_cooldown=float(rc.get("max_cooldown_seconds", 120)),
        )
        logger.info(
            "Auto-router initialized (mode=%s): chain=%s",
            rc.get("mode", "auto_rate_limit"),
            self.config.get_text_chain(),
        )

    @staticmethod
    def _estimate_tokens(messages: List[Dict[str, str]]) -> int:
        chars = sum(len(m.get("content", "")) for m in messages)
        return max(256, (chars // 4) + 512)

    def _build_attempts(self, estimated_tokens: int = 1024) -> List[Tuple[str, str]]:
        """Rank candidate models automatically by free-tier RPM/TPM headroom and cooldown state."""
        chain = self.config.get_text_chain()
        preferred: List[Tuple[str, str]] = []
        throttled: List[Tuple[str, str]] = []
        cooling: List[Tuple[float, str, str]] = []

        for model_id in chain:
            provider = self.config.get_model_provider(model_id)
            creds = self.config.get_provider_credentials(provider)
            if not creds.get("api_key") or not creds.get("base_url"):
                continue
            cd = self.tracker.cooldown_remaining(model_id)
            if cd > 0:
                cooling.append((cd, provider, model_id))
                continue
            limits = self.config.get_model_limits(model_id)
            if self.tracker.has_headroom(model_id, limits["rpm_limit"], limits["tpm_limit"], estimated_tokens):
                preferred.append((provider, model_id))
            else:
                throttled.append((provider, model_id))

        # Order: models with headroom -> throttled (no cooldown) -> soonest-to-recover cooling models
        cooling.sort(key=lambda item: item[0])
        attempts = preferred + throttled + [(p, m) for _, p, m in cooling]
        return attempts

    def get_active_model(self) -> str:
        attempts = self._build_attempts(estimated_tokens=512)
        if attempts:
            return attempts[0][1]
        return self.config.default_model

    def get_routing_telemetry(self) -> Dict[str, Any]:
        rc = self.config.get_routing_config()
        active_model = self.get_active_model()
        active_provider = self.config.get_model_provider(active_model)
        statuses = []
        for model_id in self.config.get_text_chain():
            provider = self.config.get_model_provider(model_id)
            creds = self.config.get_provider_credentials(provider)
            limits = self.config.get_model_limits(model_id)
            snap = self.tracker.snapshot(
                model=model_id,
                rpm_limit=limits["rpm_limit"],
                tpm_limit=limits["tpm_limit"],
                configured=bool(creds.get("api_key")),
            )
            statuses.append({
                "name": model_id,
                "provider": provider,
                "role": self.config.get_model_role(model_id),
                "description": self.config.get_model_description(model_id),
                "is_active": model_id == active_model,
                **snap,
            })
        return {
            "routing_mode": rc.get("mode", "auto_rate_limit"),
            "safety_ratio": float(rc.get("safety_ratio", 0.85)),
            "active_model": active_model,
            "active_provider": active_provider,
            "last_used_model": self.tracker._last_used_model,
            "last_failover_reason": self.tracker._last_failover_reason,
            "models": statuses,
        }

    async def _call_openai_compatible(
        self,
        base_url: str,
        api_key: str,
        model: str,
        messages: List[Dict[str, str]],
        estimated_tokens: int,
    ) -> str:
        url = f"{base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": model,
            "messages": messages,
            "temperature": 0.3,
            "max_tokens": 4096,
        }
        if model.startswith("nvidia/"):
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        loop = asyncio.get_running_loop()
        sem = self._semaphores.get(loop)
        if sem is None:
            sem = asyncio.Semaphore(self._max_concurrency)
            self._semaphores[loop] = sem
        async with sem:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code == 429:
                    wait_s = self._parse_retry_after(resp)
                    self.tracker.record_rate_limit(model, cooldown_seconds=wait_s, reason="HTTP 429 rate limit")
                    raise RuntimeError(f"HTTP 429 rate limit on {model} (cooldown {int(wait_s)}s)")
                if resp.status_code >= 400:
                    self.tracker.record_error(model, f"HTTP {resp.status_code}")
                    raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
                data = resp.json()
                content = data["choices"][0]["message"].get("content")
                if not content or not str(content).strip():
                    self.tracker.record_error(model, "Empty response")
                    raise RuntimeError(f"Empty content returned by model '{model}'")

                total_tokens = int((data.get("usage") or {}).get("total_tokens") or estimated_tokens)
                self.tracker.record_success(model, total_tokens)
                self._inspect_rate_limit_headers(model, resp)
                return str(content)

    def _inspect_rate_limit_headers(self, model: str, resp: httpx.Response) -> None:
        """Proactively cool down a model when provider headers report near-zero remaining quota."""
        rem_req = resp.headers.get("x-ratelimit-remaining-requests")
        rem_tok = resp.headers.get("x-ratelimit-remaining-tokens")
        try:
            if rem_req is not None and int(rem_req) <= 1:
                self.tracker.record_rate_limit(model, cooldown_seconds=30.0, reason="Remaining RPM <= 1")
                logger.info("Proactive cooldown for %s (x-ratelimit-remaining-requests=%s)", model, rem_req)
                return
        except ValueError:
            pass
        try:
            if rem_tok is not None and int(rem_tok) < 500:
                self.tracker.record_rate_limit(model, cooldown_seconds=30.0, reason="Remaining TPM < 500")
                logger.info("Proactive cooldown for %s (x-ratelimit-remaining-tokens=%s)", model, rem_tok)
        except ValueError:
            pass

    @staticmethod
    def _parse_retry_after(resp: httpx.Response) -> float:
        header = resp.headers.get("retry-after")
        if header:
            try:
                return max(5.0, min(float(header), 120.0))
            except ValueError:
                pass
        match = re.search(r"try again in\s+([0-9.]+)s", resp.text, re.IGNORECASE)
        if match:
            try:
                return max(5.0, min(float(match.group(1)) + 1.0, 120.0))
            except ValueError:
                pass
        return 60.0

    async def complete(self, prompt: str, system_prompt: Optional[str] = None) -> str:
        messages: List[Dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        estimated_tokens = self._estimate_tokens(messages)
        errors: List[str] = []
        for provider, model_id in self._build_attempts(estimated_tokens=estimated_tokens):
            creds = self.config.get_provider_credentials(provider)
            api_key = creds.get("api_key", "")
            base_url = creds.get("base_url", "")
            if not api_key or not base_url:
                errors.append(f"{provider}: missing API key or base_url in Vault (secret/jinvexa/llm)")
                continue
            try:
                result = await self._call_openai_compatible(base_url, api_key, model_id, messages, estimated_tokens)
                self.model = model_id
                return result
            except Exception as exc:
                logger.warning("Auto-router failing over from '%s' (%s): %s", provider, model_id, exc)
                errors.append(f"{provider}({model_id}): {exc}")

        logger.error("All LLM providers failed: %s", "; ".join(errors))
        return json.dumps({
            "main_topic": "General Learning",
            "subtopics": [],
            "domain": "General",
            "difficulty": "intermediate",
            "keywords": [],
        })

    async def complete_with_json(self, prompt: str, system_prompt: Optional[str] = None) -> Dict[str, Any]:
        response = await self.complete(prompt, system_prompt)
        json_match = re.search(r"\{.*\}", response, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group())
            except Exception:
                pass
        try:
            return json.loads(response)
        except Exception:
            return {}


# ==================== INITIALIZE JINVEXA AGENTS ====================

config = Config()
llm_client = MultiProviderLLMClient(config)
memory = RemoteMemoryHandler(product="jinvexa")
data_extractor = RemoteDataExtractor(product="jinvexa")
tts_connector = RemoteTTSConnector(product="jinvexa")
video_connector = RemoteVideoConnector(product="jinvexa")

concept_extractor = ConceptExtractionAgent(llm_client)
dependency_agent = DependencyAgent(llm_client)
knowledge_gap_agent = KnowledgeGapAgent(llm_client)

learning_discovery = LearningDiscoveryAgent(
    data_extractor=data_extractor,
    concept_extractor=concept_extractor,
    dependency_agent=dependency_agent,
    knowledge_gap_agent=knowledge_gap_agent,
    llm_client=llm_client,
    memory_handler=memory,
)

teaching_agent = TeachingAgent(
    llm_client=llm_client,
    memory_handler=memory,
    tts=tts_connector,
    video_generator=video_connector,
)

assignment_generator = AssignmentGeneratorAgent(
    llm_client=llm_client,
    memory_handler=memory,
)

assignment_evaluator = AssignmentEvaluatorAgent(
    llm_client=llm_client,
    memory_handler=memory,
    assignment_generator=assignment_generator,
)

assignment_tracker = AssignmentTrackerAgent(
    llm_client=llm_client,
    memory_handler=memory,
)

mentoring_agent = MentoringAgent(
    llm_client=llm_client,
    memory_handler=memory,
)

AGENT_REGISTRY = {
    "concept_extraction": concept_extractor,
    "dependency_mapping": dependency_agent,
    "knowledge_gap": knowledge_gap_agent,
    "learning_discovery": learning_discovery,
    "teaching": teaching_agent,
    "assignment_generator": assignment_generator,
    "assignment_evaluator": assignment_evaluator,
    "assignment_tracker": assignment_tracker,
    "mentoring": mentoring_agent,
}

router = APIRouter(prefix="/jinvexa", tags=["jinvexa-agents"])


# ==================== SCHEMAS ====================

class SelectModelRequest(BaseModel):
    model_name: str


class GoalStartRequest(BaseModel):
    user_id: str
    goal: str


class ReferenceStartRequest(BaseModel):
    user_id: str
    source: str


class AnswerRequest(BaseModel):
    session_id: str
    answer: str
    question_index: int


class ContinueRequest(BaseModel):
    session_id: str
    message: str


class TeachingGenerateRequest(BaseModel):
    session_id: str
    target_weeks: int = 4


class AssignmentGenerateRequest(BaseModel):
    session_id: str
    user_id: str


class AssignmentEvaluateRequest(BaseModel):
    assignment_id: str
    user_answers: Dict[str, Any]
    user_id: str


class MentoringChatRequest(BaseModel):
    user_id: str
    message: str
    conversation_id: Optional[str] = None
    session_id: Optional[str] = None
    mode: str = "session"


# ==================== HEALTH, INSTRUCTIONS & MODELS ====================

@router.get("/health")
def health():
    instruction_files = sorted(p.name for p in INSTRUCTIONS_DIR.glob("*.md"))
    nvidia_creds = config.get_provider_credentials("nvidia")
    groq_creds = config.get_provider_credentials("groq")
    return {
        "status": "ok",
        "product": "jinvexa",
        "primary_provider": config.get_model_provider(llm_client.model),
        "backup_provider": config.backup_provider,
        "model": llm_client.model,
        "backup_model": config.get_backup_model(),
        "nvidia_configured": bool(nvidia_creds.get("api_key")),
        "groq_configured": bool(groq_creds.get("api_key")),
        "agents_loaded": list(AGENT_REGISTRY.keys()),
        "instruction_files": instruction_files,
    }


@router.get("/instructions")
def list_instructions():
    return {
        name: {
            "agent": agent.name,
            "instruction_length": len(getattr(agent, "instructions", "")),
        }
        for name, agent in AGENT_REGISTRY.items()
    }


@router.get("/models")
def get_models():
    telemetry = llm_client.get_routing_telemetry()
    active_model = telemetry["active_model"]
    nvidia_creds = config.get_provider_credentials("nvidia")
    groq_creds = config.get_provider_credentials("groq")
    return {
        "routing_mode": telemetry["routing_mode"],
        "current_model": active_model,
        "primary_provider": telemetry["active_provider"],
        "backup_provider": config.backup_provider,
        "backup_model": config.get_backup_model(),
        "nvidia_configured": bool(nvidia_creds.get("api_key")),
        "groq_configured": bool(groq_creds.get("api_key")),
        "description": config.get_model_description(active_model),
        "capabilities": config.get_model_capabilities(active_model),
        "type": config.get_model_type(active_model),
        "supports_document_scan": config.supports_document_scan(active_model),
        "vision_models": config.get_vision_models(),
        "routing": telemetry,
        "available_models": [
            {
                "name": name,
                "provider": config.get_model_provider(name),
                "description": desc,
                "is_vision": name in config.get_vision_models(),
            }
            for name, desc in config.get_available_models()
        ],
    }


@router.post("/models/select")
def select_model(req: SelectModelRequest):
    raise HTTPException(
        status_code=403,
        detail="Manual model selection is disabled. Automatic free-tier rate-limit routing is active.",
    )


# ==================== DISCOVERY ====================

@router.post("/discovery/goal/start")
async def start_goal(req: GoalStartRequest):
    profile = memory.load_profile(req.user_id) or UserProfile(user_id=req.user_id)
    conversation, questions, session_id = await learning_discovery.start_goal_conversation(
        user_id=req.user_id,
        goal_statement=req.goal,
        user_profile=profile,
    )
    return {"conversation": conversation, "questions": questions, "session_id": session_id}


@router.post("/discovery/reference/start")
async def start_reference(req: ReferenceStartRequest):
    profile = memory.load_profile(req.user_id) or UserProfile(user_id=req.user_id)
    conversation, questions, session_id = await learning_discovery.start_reference_conversation(
        user_id=req.user_id,
        source=req.source,
        user_profile=profile,
    )
    return {"conversation": conversation, "questions": questions, "session_id": session_id}


@router.post("/discovery/answer")
async def process_answer(req: AnswerRequest):
    return await learning_discovery.process_answer(
        session_id=req.session_id,
        answer=req.answer,
        question_index=req.question_index,
    )


@router.post("/discovery/continue")
def continue_conversation(req: ContinueRequest):
    return learning_discovery.continue_conversation_with_memory(req.session_id, req.message)


@router.get("/discovery/session/{session_id}/summary")
def session_summary(session_id: str):
    return learning_discovery.get_session_summary(session_id)


# ==================== TEACHING ====================

@router.get("/teaching/sessions")
def list_teaching_sessions():
    return {"sessions": teaching_agent.list_available_sessions()}


@router.post("/teaching/generate")
async def generate_course(req: TeachingGenerateRequest):
    return await teaching_agent.generate_course_from_session(
        session_id=req.session_id,
        target_weeks=req.target_weeks,
    )


@router.get("/teaching/status/{session_id}")
def teaching_status(session_id: str):
    return teaching_agent.get_course_status(session_id)


# ==================== ASSIGNMENTS ====================

@router.post("/assignments/generate")
async def generate_assignment(req: AssignmentGenerateRequest):
    return await assignment_generator.generate_assignment(
        session_id=req.session_id,
        user_id=req.user_id,
    )


@router.post("/assignments/evaluate")
async def evaluate_assignment(req: AssignmentEvaluateRequest):
    return await assignment_evaluator.evaluate_assignment(
        assignment_id=req.assignment_id,
        user_answers=req.user_answers,
        user_id=req.user_id,
    )


@router.get("/assignments/progress/{user_id}")
def get_progress(user_id: str):
    return assignment_tracker.get_user_progress(user_id)


@router.get("/assignments/certificate/{user_id}")
def get_certificate(user_id: str):
    return assignment_tracker.get_certificate_eligibility(user_id)


@router.post("/assignments/progress/{user_id}/save")
def save_progress(user_id: str):
    assignment_tracker.save_progress_summary(user_id)
    return {"status": "saved"}


# ==================== MENTORING ====================

@router.post("/mentoring/chat")
async def mentoring_chat(req: MentoringChatRequest):
    return await mentoring_agent.chat(
        user_id=req.user_id,
        message=req.message,
        conversation_id=req.conversation_id,
        session_id=req.session_id,
        mode=req.mode,
    )


@router.get("/mentoring/conversations/{user_id}")
def list_mentoring_conversations(user_id: str):
    return {"conversations": mentoring_agent.list_conversations(user_id)}


@router.get("/mentoring/conversations/{conversation_id}/info")
def get_mentoring_conv_info(conversation_id: str):
    return mentoring_agent.get_conversation_info(conversation_id)


@router.get("/mentoring/session-topic/{session_id}")
def get_mentoring_session_topic(session_id: str):
    return {"topic": mentoring_agent.get_session_topic(session_id)}
