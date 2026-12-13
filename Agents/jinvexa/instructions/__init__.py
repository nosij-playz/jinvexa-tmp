"""Instruction loader for Jinvexa AI Agents."""

from pathlib import Path

INSTRUCTIONS_DIR = Path(__file__).resolve().parent


def load_instruction(name: str, default: str = "") -> str:
    """Load markdown instructions for an agent from Agents/instructions/<name>.md."""
    filename = name if name.endswith(".md") else f"{name}.md"
    path = INSTRUCTIONS_DIR / filename
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return default
