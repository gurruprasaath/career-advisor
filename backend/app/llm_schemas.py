"""Pydantic output models for schema-constrained LLM calls (added per task)."""
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator


def _clamp(v, lo, hi, cast):
    # Bounds stay on the Field (they shape the format sent to Ollama); this
    # makes one out-of-range number clamp instead of discarding the output.
    try:
        return cast(min(max(float(v), lo), hi))
    except (TypeError, ValueError):
        return v  # non-numeric: let normal validation fail


class ExtractedSkill(BaseModel):
    mention: str
    level: Literal["beginner", "intermediate", "advanced"]
    depth_score: int = Field(ge=1, le=10)
    evidence: str

    @field_validator("depth_score", mode="before")
    @classmethod
    def _clamp_depth(cls, v):
        return _clamp(v, 1, 10, int)


class ProfileExtraction(BaseModel):
    skills: list[ExtractedSkill]


class Critique(BaseModel):
    feasibility: float = Field(ge=1, le=5)
    groundedness: float = Field(ge=1, le=5)
    coverage: float = Field(ge=1, le=5)
    realism: float = Field(ge=1, le=5)
    issues: list[str]
    revision_request: str

    @field_validator("feasibility", "groundedness", "coverage", "realism", mode="before")
    @classmethod
    def _clamp_score(cls, v):
        return _clamp(v, 1, 5, float)


class QuizQuestion(BaseModel):
    question: str = Field(min_length=1)
    options: list[str] = Field(min_length=4, max_length=4)
    correct_index: int = Field(ge=0, le=3)


class Quiz(BaseModel):
    questions: list[QuizQuestion]

    @field_validator("questions", mode="before")
    @classmethod
    def _drop_bad(cls, v):
        if not isinstance(v, list):
            return v
        good = []
        for item in v:
            try:
                good.append(QuizQuestion.model_validate(item))
            except ValidationError:
                pass
        return good


class InterviewTipsDraft(BaseModel):
    focus_topics: list[str]
    common_questions: list[str]
    advice: str


class SkillPicks(BaseModel):
    skill_id: str
    candidate_ids: list[str]


class CuratorPicks(BaseModel):
    picks: list[SkillPicks]


class PlanStepDraft(BaseModel):
    skill_id: str
    objective: str = ""
    milestone: str = ""
    # Unbounded on purpose: the planner replaces out-of-range/zero weeks with a
    # deterministic estimate, so a bad number must not discard the whole draft.
    estimated_weeks: float = 0.0

    @field_validator("objective", "milestone", mode="before")
    @classmethod
    def _none_to_empty(cls, v):
        return "" if v is None else v

    @field_validator("estimated_weeks", mode="before")
    @classmethod
    def _tolerant_weeks(cls, v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return 0.0


class PlanDraft(BaseModel):
    steps: list[PlanStepDraft]
    rationale: str = ""

    @field_validator("rationale", mode="before")
    @classmethod
    def _rationale_none(cls, v):
        return "" if v is None else v

    @field_validator("steps", mode="before")
    @classmethod
    def _drop_bad_steps(cls, v):
        if not isinstance(v, list):
            return v
        good = []
        for item in v:
            try:
                good.append(PlanStepDraft.model_validate(item))
            except ValidationError:
                pass
        return good


class RationaleOut(BaseModel):
    skill_id: str
    rationale: str = ""

    @field_validator("rationale", mode="before")
    @classmethod
    def _none_to_empty(cls, v):
        return "" if v is None else v


class Rationales(BaseModel):
    items: list[RationaleOut]

    @field_validator("items", mode="before")
    @classmethod
    def _drop_bad(cls, v):
        if not isinstance(v, list):
            return v
        good = []
        for item in v:
            try:
                good.append(RationaleOut.model_validate(item))
            except ValidationError:
                pass
        return good
