"""Quiz Agent — generates a short multiple-choice check for one path step.

The Quiz schema enforces 4 options and an in-range correct_index; output
that violates it raises ValueError from chat_json (LLMUnavailable if Ollama
is down) and is left to the caller to map.
"""
import logging

from ..core.llm import chat_json
from ..llm_schemas import Quiz

log = logging.getLogger(__name__)

QUIZ_PROMPT = """You are writing a short comprehension check for a student who just studied "{skill}".
Their learning objective was: "{objective}"

Write 3 multiple-choice questions that test whether they actually understood this
objective (not trivia). Each question has exactly 4 options and exactly one
correct answer.
"""


def generate_quiz(skill_name: str, objective: str) -> list[dict]:
    quiz = chat_json(QUIZ_PROMPT.format(skill=skill_name, objective=objective), Quiz)
    return [q.model_dump() for q in quiz.questions]
