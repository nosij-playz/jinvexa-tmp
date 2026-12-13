"""Jinvexa AI Agents router mounted at /jinvexa inside the Agents container."""

import asyncio
import json
import logging
import re
from typing import Any, Dict, Optional

import ollama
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


class OllamaLLMClient:
    """Ollama LLM Client configured via config.yaml + HashiCorp Vault."""

    def __init__(self, config: Config):
        self.config = config
        self.model = config.get_model()
        self.host = config.get_ollama_host()
        logger.info("OllamaLLMClient initialized: model=%s host=%s", self.model, self.host)

    def _client(self) -> ollama.Client:
        self.host = self.config.get_ollama_host()
        return ollama.Client(host=self.host)

    async def complete(self, prompt: str, system_prompt: Optional[str] = None) -> str:
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        try:
            client = self._client()
            response = await asyncio.to_thread(
                client.chat,
                model=self.model,
                messages=messages,
                options={"temperature": 0.3, "num_predict": 2000},
            )
            if hasattr(response, "message"):
                if hasattr(response.message, "content"):
                    return response.message.content
                if isinstance(response.message, dict):
                    return response.message.get("content", "")
            elif isinstance(response, dict):
                return response.get("message", {}).get("content", "")
            return str(response)
        except Exception as exc:
            logger.error("Ollama API Error: %s", exc)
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
llm_client = OllamaLLMClient(config)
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
    return {
        "status": "ok",
        "product": "jinvexa",
        "model": llm_client.model,
        "ollama_host": config.get_ollama_host(),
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
    return {
        "current_model": current,
        "ollama_host": config.get_ollama_host(),
        "description": config.get_model_description(current),
        "capabilities": config.get_model_capabilities(current),
        "type": config.get_model_type(current),
        "supports_document_scan": config.supports_document_scan(current),
        "vision_models": config.get_vision_models(),
        "available_models": [
            {
                "name": name,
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
    return {"status": "updated", "model": req.model_name}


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
