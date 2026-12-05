"""Pydantic output models for schema-constrained LLM calls (added per task)."""
from typing import Literal

from pydantic import BaseModel, Field


class ExtractedSkill(BaseModel):
    mention: str
    level: Literal["beginner", "intermediate", "advanced"]
    depth_score: int = Field(ge=1, le=10)
    evidence: str


class ProfileExtraction(BaseModel):
    skills: list[ExtractedSkill]


class Critique(BaseModel):
    feasibility: float = Field(ge=1, le=5)
    groundedness: float = Field(ge=1, le=5)
    coverage: float = Field(ge=1, le=5)
    realism: float = Field(ge=1, le=5)
    issues: list[str]
    revision_request: str


class QuizQuestion(BaseModel):
    question: str
    options: list[str] = Field(min_length=4, max_length=4)
    correct_index: int = Field(ge=0, le=3)


class Quiz(BaseModel):
    questions: list[QuizQuestion]


class InterviewTipsDraft(BaseModel):
    focus_topics: list[str]
    common_questions: list[str]
    advice: str
