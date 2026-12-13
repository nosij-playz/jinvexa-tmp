"""Jinvexa AI Agents router mounted at /jinvexa inside the Agents container."""

import asyncio
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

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


class MultiProviderLLMClient:
    """OpenAI-compatible LLM client with NVIDIA NIM primary and GroqCloud backup via Vault."""

    def __init__(self, config: Config, timeout: float = 25.0, max_concurrency: int = 3):
        self.config = config
        self.model = config.get_model()
        self.timeout = timeout
        self._semaphore = asyncio.Semaphore(max_concurrency)
        logger.info(
            "MultiProviderLLMClient initialized: primary=%s (%s) backup=%s (%s)",
            self.config.get_model_provider(self.model),
            self.model,
            self.config.backup_provider,
            self.config.get_backup_model(),
        )

    def _build_attempts(self) -> List[Tuple[str, str]]:
        primary_provider = self.config.get_model_provider(self.model)
        attempts: List[Tuple[str, str]] = [(primary_provider, self.model)]
        if primary_provider != self.config.backup_provider:
            attempts.append((self.config.backup_provider, self.config.get_backup_model()))
        else:
            attempts.append((self.config.default_provider, self.config.default_model))
        return attempts

    async def _call_openai_compatible(
        self,
        base_url: str,
        api_key: str,
        model: str,
        messages: List[Dict[str, str]],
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
        async with self._semaphore:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                for attempt in range(2):
                    resp = await client.post(url, headers=headers, json=payload)
                    if resp.status_code == 429 and attempt == 0:
                        wait_s = self._parse_retry_after(resp)
                        logger.warning("Rate limit (429) on %s; retrying once in %.2fs", model, wait_s)
                        await asyncio.sleep(wait_s)
                        continue
                    if resp.status_code >= 400:
                        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:300]}")
                    data = resp.json()
                    content = data["choices"][0]["message"].get("content")
                    if not content or not str(content).strip():
                        raise RuntimeError(f"Empty content returned by model '{model}'")
                    return str(content)
        raise RuntimeError(f"Exhausted retries for model '{model}'")

    @staticmethod
    def _parse_retry_after(resp: httpx.Response) -> float:
        header = resp.headers.get("retry-after")
        if header:
            try:
                return max(0.5, min(float(header), 4.0))
            except ValueError:
                pass
        match = re.search(r"try again in\s+([0-9.]+)s", resp.text, re.IGNORECASE)
        if match:
            try:
                return max(0.5, min(float(match.group(1)) + 0.3, 4.5))
            except ValueError:
                pass
        return 2.0

    async def complete(self, prompt: str, system_prompt: Optional[str] = None) -> str:
        messages: List[Dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        errors: List[str] = []
        for provider, model_id in self._build_attempts():
            creds = self.config.get_provider_credentials(provider)
            api_key = creds.get("api_key", "")
            base_url = creds.get("base_url", "")
            if not api_key or not base_url:
                errors.append(f"{provider}: missing API key or base_url in Vault (secret/jinvexa/llm)")
                continue
            try:
                return await self._call_openai_compatible(base_url, api_key, model_id, messages)
            except Exception as exc:
                logger.warning("LLM provider '%s' (%s) failed: %s; failing over...", provider, model_id, exc)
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
    current = config.get_model()
    nvidia_creds = config.get_provider_credentials("nvidia")
    groq_creds = config.get_provider_credentials("groq")
    return {
        "current_model": current,
        "primary_provider": config.get_model_provider(current),
        "backup_provider": config.backup_provider,
        "backup_model": config.get_backup_model(),
        "nvidia_configured": bool(nvidia_creds.get("api_key")),
        "groq_configured": bool(groq_creds.get("api_key")),
        "description": config.get_model_description(current),
        "capabilities": config.get_model_capabilities(current),
        "type": config.get_model_type(current),
        "supports_document_scan": config.supports_document_scan(current),
        "vision_models": config.get_vision_models(),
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
    if not config.set_model(req.model_name):
        raise HTTPException(status_code=400, detail=f"Unknown model: {req.model_name}")
    llm_client.model = req.model_name
    return {"status": "updated", "model": req.model_name, "provider": config.get_model_provider(req.model_name)}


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
    return await teaching_agent.generate_course_from_session(session_id=req.session_id)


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
