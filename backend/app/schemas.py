"""Pydantic models shared across agents, gap engine, and API."""
from typing import Literal, Optional

from pydantic import BaseModel, Field

MasteryLevel = Literal["none", "beginner", "intermediate", "advanced"]

MASTERY_SCORE: dict[str, float] = {
    "none": 0.0,
    "beginner": 1.0,
    "intermediate": 2.0,
    "advanced": 3.0,
}


class StudentSkill(BaseModel):
    """A skill the student has, mapped onto the taxonomy."""
    skill_id: str
    name: str
    level: MasteryLevel = "beginner"
    depth_score: int = 1  # 1-10 score for personalization
    evidence: str = ""  # phrase from the student's own text that supports this

class ResumeReviewResult(BaseModel):
    strengths: list[str] = []
    weaknesses: list[str] = []
    formatting_feedback: str = ""
    overall_impression: str = ""



class StudentProfile(BaseModel):
    raw_text: str = ""
    skills: list[StudentSkill] = []
    education: str = ""
    interests: list[str] = []
    hours_per_week: int = 10
    target_role: str = ""


class Subtopic(BaseModel):
    """One curated, ordered sub-topic of a taxonomy skill (skill_subtopics.json)."""
    id: str
    name: str
    level: Literal["beginner", "intermediate", "advanced"]


class SkillDemand(BaseModel):
    """One skill demanded by the market, with evidence from real postings."""
    skill_id: str
    name: str
    frequency: int  # number of postings mentioning it
    share: float  # frequency / postings analysed
    posting_ids: list[str] = []  # evidence trail


class MarketDemandProfile(BaseModel):
    target_role: str
    postings_analysed: int
    skills: list[SkillDemand] = []
    source: str = "unknown"
    as_of: str | None = None


class SkillGap(BaseModel):
    skill_id: str
    name: str
    demand_share: float
    current_level: MasteryLevel
    required_level: MasteryLevel
    gap_size: float  # required - current mastery score
    priority: float  # demand_share * gap_size


class GapReport(BaseModel):
    target_role: str
    gaps: list[SkillGap] = []
    strengths: list[str] = []  # demanded skills the student already has


class PathResource(BaseModel):
    course_id: str
    title: str
    provider: str
    url: str
    free: bool = True


class PathStep(BaseModel):
    order: int
    skill_id: str
    skill_name: str
    objective: str
    resources: list[PathResource] = []
    estimated_weeks: float = 1.0
    milestone: str = ""
    subtopics: list[Subtopic] = []
    roadmap_url: str = ""


class RepoChatRequest(BaseModel):
    query: str


class RepoChatResponse(BaseModel):
    answer: str


class LearningPath(BaseModel):
    target_role: str
    steps: list[PathStep] = []
    total_weeks: float = 0.0
    rationale: str = ""


class SetAsideStep(BaseModel):
    """A gap step taken out of the plan because the rules could not repair it."""
    skill_id: str
    skill_name: str
    reason: str
    roadmap_url: str = ""


class FGCRCritique(BaseModel):
    """Verifier scores on the FGCR rubric (each 1-5)."""
    feasibility: float = Field(ge=0, le=5)
    groundedness: float = Field(ge=0, le=5)
    coverage: float = Field(ge=0, le=5)
    realism: float = Field(ge=0, le=5)
    passed: bool
    issues: list[str] = []
    revision_request: str = ""

    @property
    def mean_score(self) -> float:
        return (self.feasibility + self.groundedness + self.coverage + self.realism) / 4


class AdvisorResult(BaseModel):
    profile: StudentProfile
    demand: MarketDemandProfile
    gap_report: GapReport
    path: Optional[LearningPath] = None
    critique: Optional[FGCRCritique] = None
    resume_review: Optional[ResumeReviewResult] = None
    revisions_used: int = 0
    notes: list[str] = []
    repairs: list[str] = []
    set_aside: list[SetAsideStep] = []


class AdviseRequest(BaseModel):
    resume_text: str = Field(min_length=1, max_length=20000)
    target_role: str = Field(min_length=1)
    hours_per_week: int = Field(10, ge=1, le=60)
    education: str = ""


class JobEvent(BaseModel):
    t: float  # seconds since the job started
    stage: str
    msg: str


class AdviseJobView(BaseModel):
    job_id: str
    status: Literal["queued", "running", "done", "failed"]
    cached: bool
    events: list[JobEvent] = []
    result: AdvisorResult | None = None
    error: str | None = None
    journey_id: int | None = None

class JobRecommendation(BaseModel):
    posting_id: str
    title: str
    company: str
    location: str
    url: str = ""
    score: float
    matched_skills: list[str] = []

class InterviewTips(BaseModel):
    role: str
    focus_topics: list[str] = []
    common_questions: list[str] = []
    advice: str = ""


class LeetcodeSummary(BaseModel):
    username: str
    easy: int
    medium: int
    hard: int
    total: int
    dsa_depth: Optional[int] = None
    weak_topics: list[str] = []
    last_accepted_at: Optional[str] = None
    synced_at: Optional[str] = None
    insights: Optional[dict] = None


class UserCreate(BaseModel):
    email: str
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str



class ProgressUpdate(BaseModel):
    confidence_rating: int | None = None
    minutes_delta: int = Field(0, ge=0, le=1440)


class QuizQuestionView(BaseModel):
    question: str
    options: list[str]


class QuizView(BaseModel):
    quiz_id: int
    questions: list[QuizQuestionView]  # never includes correct_index


class QuizSubmit(BaseModel):
    answers: list[int]
