"""Verifier / Critic Agent — FGCR rubric.

  F  Feasibility   prerequisite order respected in the step sequence
  G  Groundedness  every resource exists in the course catalog and actually
                   teaches that step's skill; every sub-topic is in the
                   curated curriculum
  C  Coverage      the top-priority gaps all appear in the path
  R  Realism       week estimates sane per-step and in total

Rule checks (plan_rules) are deterministic and independent of the planner;
plan_repair fixes or sets aside what fails them. The LLM adds an advisory
pass — pedagogical soundness, objective quality — whose scores are never
capped and never decide `passed`.
"""
import json
import logging
from dataclasses import dataclass

from ..config import get_settings
from ..core.llm import LLMUnavailable, chat_json
from ..core.plan_repair import Repair, repair_path
from ..core.plan_rules import RuleIssue, check_plan
from ..llm_schemas import Critique
from ..schemas import FGCRCritique, GapReport, LearningPath, SetAsideStep, StudentProfile

log = logging.getLogger(__name__)

COVERAGE_TOP_N = 5
RULES_VERSION = "2026-12-r1"  # bump when plan_rules / plan_repair behaviour changes; feeds the cache key

CRITIQUE_PROMPT = """You are a strict reviewer of learning paths for a career-advisor system. Score this path for a student targeting "{role}" ({hours} h/week available).

Rubric — score each 1-5 (5 = excellent):
- feasibility: is the ordering pedagogically sensible beyond mere prerequisites?
- groundedness: do objectives and milestones stay concrete and specific to the step's skill?
- coverage: does the path address the student's most important gaps (listed below)?
- realism: are the week estimates believable at {hours} h/week?

Top gaps (priority order): {gaps}

Path:
{path_json}
"""


def _compact_path(path: LearningPath) -> str:
    """Only what the critique reads: no URLs, no sub-topic objects, no indentation."""
    keep = {"order", "skill_name", "estimated_weeks", "objective", "milestone"}
    return json.dumps([s.model_dump(include=keep) for s in path.steps], separators=(",", ":"))


@dataclass
class RuleOutcome:
    path: LearningPath
    repairs: list[Repair]
    set_aside: list[SetAsideStep]
    issues_before: list[RuleIssue]


def enforce_rules(path: LearningPath, gap_report: GapReport, profile: StudentProfile) -> RuleOutcome:
    """check -> repair (re-checks and sets aside internally). No model call."""
    issues_before = check_plan(path, gap_report, profile)
    delivered, repairs, set_aside = repair_path(path, gap_report, profile, issues_before)
    return RuleOutcome(delivered, repairs, set_aside, issues_before)


def _full_path(path: LearningPath) -> str:
    rows = []
    for s in path.steps:
        row = s.model_dump(include={"order", "skill_name", "estimated_weeks", "objective", "milestone"})
        row["resources"] = [r.title for r in s.resources]
        row["subtopics"] = [f"{t.name} ({t.level})" for t in s.subtopics]
        rows.append(row)
    return json.dumps(rows, separators=(",", ":"))


def advisory_critique(path: LearningPath, gap_report: GapReport, profile: StudentProfile, *,
                      full_view: bool = False, model: str | None = None) -> tuple[Critique | None, list[str]]:
    """The model's qualitative opinion. Advice only: never capped, never decides `passed`."""
    try:
        data = chat_json(CRITIQUE_PROMPT.format(
            role=path.target_role, hours=profile.hours_per_week,
            gaps=", ".join(f"{g.name} (p={g.priority})" for g in gap_report.gaps[:COVERAGE_TOP_N]),
            path_json=_full_path(path) if full_view else _compact_path(path),
        ), Critique, model=model)
        return data, []
    except LLMUnavailable as e:
        return None, [f"Verifier ran WITHOUT the LLM (rule checks only): {e}"]
    except Exception as e:
        log.warning("verifier LLM failed: %s", e)
        return None, [f"Verifier LLM failed ({type(e).__name__}); rule checks only."]


@dataclass
class VerifyOutcome:
    path: LearningPath
    critique: FGCRCritique
    notes: list[str]
    repairs: list[str]
    set_aside: list[SetAsideStep]

    @property
    def advisory_low(self) -> bool:
        return self.critique.mean_score < get_settings().verifier_pass_threshold


def verify_plan(path: LearningPath, gap_report: GapReport, profile: StudentProfile) -> VerifyOutcome:
    out = enforce_rules(path, gap_report, profile)
    data, notes = advisory_critique(out.path, gap_report, profile)
    # passed = no rule issue left in what is delivered; recomputed here, not trusted from repair
    residual = check_plan(out.path, gap_report, profile,
                          set_aside_ids=frozenset(a.skill_id for a in out.set_aside))
    scores = {d: getattr(data, d) if data else 5.0
              for d in ("feasibility", "groundedness", "coverage", "realism")}
    advice = data.issues[:6] if data else []
    critique = FGCRCritique(**scores, passed=not residual, issues=advice,
                            revision_request=data.revision_request if data else "")
    outcome = VerifyOutcome(out.path, critique, notes, [r.text for r in out.repairs], out.set_aside)
    if outcome.advisory_low and not critique.revision_request:
        critique.revision_request = " ".join(advice)
    return outcome
