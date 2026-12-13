"""SessionMemory dataclass shared across Jinvexa services."""

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class SessionMemory:
    """Represents a complete session memory."""

    session_id: str
    user_id: str
    mode: str  # "goal" or "reference"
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

    def to_dict(self) -> Dict:
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "mode": self.mode,
            "created_at": self.created_at,
            "last_accessed": self.last_accessed,
            "conversation_history": self.conversation_history,
            "extracted_data": self.extracted_data,
            "concepts": self.concepts,
            "knowledge_graph": self.knowledge_graph,
            "gap_analysis": self.gap_analysis,
            "learning_plan": self.learning_plan,
            "user_profile": self.user_profile,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "SessionMemory":
        return cls(**data)
