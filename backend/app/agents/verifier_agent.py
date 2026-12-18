"""Verifier / Critic Agent — FGCR rubric.

  F  Feasibility   prerequisite order respected in the step sequence
  G  Groundedness  every resource exists in the course catalog and actually
                   teaches that step's skill; every sub-topic is in the
                   curated curriculum
  C  Coverage      the top-priority gaps all appear in the path
  R  Realism       week estimates sane per-step and in total

Hard checks are deterministic (they re-verify independently of the
planner). The LLM adds a qualitative pass — pedagogical soundness,
objective quality — and can flag issues the rules cannot. Deterministic
failures cap the corresponding dimension regardless of LLM opinion.
"""
import json
import logging
from dataclasses import dataclass

from ..config import get_settings
from ..core.llm import LLMUnavailable, chat_json
from ..core.plan_repair import Repair, repair_path
from ..core.plan_rules import RuleIssue, check_plan
from ..core.taxonomy import load_taxonomy, subtopics_for
from ..core.vectorstore import courses_collection, with_fresh
from ..llm_schemas import Critique
from ..schemas import FGCRCritique, GapReport, LearningPath, SetAsideStep, StudentProfile

log = logging.getLogger(__name__)

COVERAGE_TOP_N = 5
MAX_TOTAL_WEEKS = 40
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


def _hard_checks(path: LearningPath, gap_report: GapReport,
                 profile: StudentProfile) -> tuple[dict[str, float], list[str]]:
    """Deterministic score caps per dimension + issues found."""
    caps = {"feasibility": 5.0, "groundedness": 5.0, "coverage": 5.0, "realism": 5.0}
    issues: list[str] = []
    taxonomy = load_taxonomy()

    # F: prerequisites must come before dependants within the path
    position = {s.skill_id: s.order for s in path.steps}
    for step in path.steps:
        for pre in taxonomy[step.skill_id].prerequisites if step.skill_id in taxonomy else []:
            if pre in position and position[pre] > step.order:
                caps["feasibility"] = 2.0
                issues.append(f"'{taxonomy[pre].name}' must come before '{step.skill_name}'.")

    # G: resources must exist in the catalog and teach the right skill
    catalog = with_fresh(courses_collection, lambda c: c.get())
    catalog_skill = dict(zip(catalog["ids"], [m["skill_id"] for m in catalog["metadatas"]]))
    for step in path.steps:
        # a skill the catalog has no course for is the catalog's gap, not the plan's fault
        if not step.resources and step.skill_id in catalog_skill.values():
            caps["groundedness"] = min(caps["groundedness"], 3.0)
            issues.append(f"No resources attached for '{step.skill_name}'.")
        for r in step.resources:
            if catalog_skill.get(r.course_id) != step.skill_id:  # YouTube included: it's in the catalog now
                caps["groundedness"] = 1.0
                issues.append(f"Resource '{r.title}' is not a catalog course for "
                              f"'{step.skill_name}' (possible hallucination).")

    # G: sub-topics must come from the curated curriculum (nothing invented)
    for step in path.steps:
        curated = {t.id for t in subtopics_for(step.skill_id)}
        for t in step.subtopics:
            if t.id not in curated:
                caps["groundedness"] = 1.0
                issues.append(f"Sub-topic '{t.name}' is not in the curated curriculum "
                              f"for {step.skill_name}")

    # C: top-priority gaps must be covered
    top = [g for g in gap_report.gaps[:COVERAGE_TOP_N]]
    missing = [g.name for g in top if g.skill_id not in position]
    if missing:
        caps["coverage"] = 2.0
        issues.append("Path misses top-priority gaps: " + ", ".join(missing))

    # R: sane durations
    for step in path.steps:
        if not 0.5 <= step.estimated_weeks <= 8:
            caps["realism"] = min(caps["realism"], 2.0)
            issues.append(f"Unrealistic duration for '{step.skill_name}': "
                          f"{step.estimated_weeks} weeks.")
    if path.total_weeks > MAX_TOTAL_WEEKS:
        caps["realism"] = min(caps["realism"], 3.0)
        issues.append(f"Total {path.total_weeks} weeks exceeds {MAX_TOTAL_WEEKS}-week horizon.")

    return caps, issues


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


def verify_path(path: LearningPath, gap_report: GapReport,
                profile: StudentProfile) -> tuple[FGCRCritique, list[str]]:
    notes: list[str] = []
    caps, hard_issues = _hard_checks(path, gap_report, profile)

    scores = dict(caps)  # default: deterministic result stands alone
    llm_issues: list[str] = []
    revision_request = ""
    try:
        data = chat_json(CRITIQUE_PROMPT.format(
            role=path.target_role, hours=profile.hours_per_week,
            gaps=", ".join(f"{g.name} (p={g.priority})" for g in gap_report.gaps[:COVERAGE_TOP_N]),
            path_json=_compact_path(path),
        ), Critique)
        for dim in scores:
            # deterministic failures cap the LLM's opinion
            scores[dim] = min(getattr(data, dim), caps[dim])
        llm_issues = data.issues[:6]
        revision_request = data.revision_request
    except LLMUnavailable as e:
        notes.append(f"Verifier ran WITHOUT the LLM (rule checks only): {e}")
    except Exception as e:
        log.warning("verifier LLM failed: %s", e)
        notes.append(f"Verifier LLM failed ({type(e).__name__}); rule checks only.")

    issues = hard_issues + [i for i in llm_issues if i not in hard_issues]
    if hard_issues and not revision_request:
        revision_request = "Fix these verified problems: " + " ".join(hard_issues)

    mean = sum(scores.values()) / 4
    passed = mean >= get_settings().verifier_pass_threshold and not hard_issues
    critique = FGCRCritique(
        feasibility=scores["feasibility"], groundedness=scores["groundedness"],
        coverage=scores["coverage"], realism=scores["realism"],
        passed=passed, issues=issues,
        revision_request="" if passed else revision_request,
    )
    return critique, notes
