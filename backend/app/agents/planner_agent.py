"""Curriculum Planner Agent.

Design principle: the LLM never invents resources. Courses are retrieved
from the catalog per gap skill; step order is fixed deterministically by
prerequisite topology. The LLM contributes what it is good at — writing
learning objectives, milestones, and calibrating week estimates — inside
that verified scaffold.
"""
import logging

from ..core.llm import LLMUnavailable, chat_json
from ..core.plan_rules import MIN_STEP_WEEKS, formula_weeks, max_step_weeks
from ..core.taxonomy import prerequisite_order, roadmap_url_for, select_subtopics
from ..llm_schemas import PlanDraft
from ..schemas import GapReport, LearningPath, PathResource, PathStep, SkillGap, StudentProfile
from .resource_curator_agent import CurateItem, curate_resources_batch

log = logging.getLogger(__name__)

MAX_PATH_SKILLS = 8

PLAN_PROMPT = """You are a curriculum planner for a career-advisor system. A student targeting the role "{role}" can study {hours} hours/week.

For each skill below, write (the objective and milestone must cover that skill's listed sub-topics):
- "objective": one concrete, measurable learning objective (what they can DO afterwards), at most 15 words
- "milestone": a small verifiable deliverable (e.g., "build and deploy X", "solve N problems"), at most 15 words
- "estimated_weeks": realistic weeks at {hours} h/week given the gap shown (0.5 to {max_weeks:g} per skill)

Guidelines:
- For 'REST API Design', avoid duplicating Node.js basic CRUD; focus on deeper API concepts like OpenAPI specs, versioning, or security.
- For 'Software Testing', assign at least 3 weeks to ensure sufficient time for 80% full-stack coverage.
- For 'Authentication & Authorization', the milestone should explicitly involve a concrete implementation tutorial (e.g., Auth0 or Firebase quickstart).

Skills (in fixed prerequisite order — do NOT reorder):
{skills_block}

{revision_block}
Also write a short "rationale" (1-2 sentences) explaining the ordering and focus of
the path as a whole. Do NOT state a total duration or week count in the rationale —
the exact total is computed separately from your per-step estimates.

Return ONLY JSON, with no other fields:
{{"steps": [{{"skill_id": "...", "objective": "...", "milestone": "...", "estimated_weeks": <number>}}],
  "rationale": "..."}}
"""


def depth_score_for(profile: StudentProfile, skill_id: str) -> int:
    for s in profile.skills:
        if s.skill_id == skill_id:
            return getattr(s, "depth_score", 1)
    return 1


def template_objective(gap: SkillGap, target_role: str) -> str:
    return (f"Reach {gap.required_level} level in {gap.name} "
            f"(demanded by {gap.demand_share:.0%} of {target_role} postings).")


def template_milestone(skill_name: str) -> str:
    return f"Complete a hands-on exercise or mini-project using {skill_name}."


def build_step(gap: SkillGap, profile: StudentProfile, order: int = 1) -> PathStep:
    """Deterministic step (no LLM): template text, formula weeks, curated resources."""
    subtopics = select_subtopics(gap.skill_id, gap.current_level, gap.required_level)
    objective = template_objective(gap, profile.target_role)
    curated = curate_resources_batch([{
        "skill_id": gap.skill_id, "skill_name": gap.name,
        "depth_score": depth_score_for(profile, gap.skill_id), "objective": objective}])
    return PathStep(
        order=order, skill_id=gap.skill_id, skill_name=gap.name, objective=objective,
        milestone=template_milestone(gap.name),
        resources=curated.get(gap.skill_id, []),
        estimated_weeks=formula_weeks(len(subtopics), profile.hours_per_week),
        subtopics=subtopics, roadmap_url=roadmap_url_for(gap.skill_id),
    )


def build_path(profile: StudentProfile, gap_report: GapReport,
               revision_request: str = "") -> tuple[LearningPath, list[str]]:
    notes: list[str] = []
    top_gaps = gap_report.gaps[:MAX_PATH_SKILLS]
    if not top_gaps:
        return LearningPath(target_role=gap_report.target_role, steps=[],
                            rationale="No significant skill gaps — the profile already "
                                      "meets market demand for this role."), notes

    gap_by_id = {g.skill_id: g for g in top_gaps}
    ordered_ids = prerequisite_order(list(gap_by_id.keys()))
    subtopics_by_id = {
        sid: select_subtopics(sid, gap_by_id[sid].current_level, gap_by_id[sid].required_level)
        for sid in ordered_ids
    }

    skills_block = "\n".join(
        f"- {gap_by_id[sid].name} (skill_id: {sid}; current: {gap_by_id[sid].current_level}; "
        f"required: {gap_by_id[sid].required_level}; demanded by "
        f"{gap_by_id[sid].demand_share:.0%} of postings; sub-topics: "
        f"{', '.join(t.name for t in subtopics_by_id[sid]) or 'none listed'})"
        for sid in ordered_ids
    )
    revision_block = (
        f"IMPORTANT — a verifier rejected the previous draft. Fix this:\n{revision_request}\n"
        if revision_request else ""
    )

    llm_steps: dict[str, dict] = {}
    rationale = ""
    try:
        draft = chat_json(PLAN_PROMPT.format(
            role=gap_report.target_role, hours=profile.hours_per_week,
            max_weeks=max_step_weeks(profile.hours_per_week), skills_block=skills_block, revision_block=revision_block,
        ), PlanDraft)
        rationale = draft.rationale
        for step in draft.steps:
            if step.skill_id in gap_by_id:
                llm_steps[step.skill_id] = step.model_dump()
    except LLMUnavailable as e:
        notes.append(f"Planner ran WITHOUT the LLM (template objectives): {e}")
    except Exception as e:
        log.warning("planner LLM failed: %s", e)
        notes.append(f"Planner LLM failed ({type(e).__name__}); used template objectives.")

    steps: list[PathStep] = []
    curate_items: list[CurateItem] = []
    for order, sid in enumerate(ordered_ids, start=1):
        gap = gap_by_id[sid]
        llm_step = llm_steps.get(sid, {})
        try:
            weeks = float(llm_step.get("estimated_weeks", 0)) or 0.0
        except (TypeError, ValueError):
            weeks = 0.0
        subtopics = subtopics_by_id[sid]
        if not MIN_STEP_WEEKS <= weeks <= max_step_weeks(profile.hours_per_week):
            weeks = formula_weeks(len(subtopics), profile.hours_per_week)
        depth_score = depth_score_for(profile, sid)
        obj_text = str(llm_step.get("objective", "")) or template_objective(gap, gap_report.target_role)

        curate_items.append({"skill_id": sid, "skill_name": gap.name,
                             "depth_score": depth_score, "objective": obj_text})
        steps.append(PathStep(
            order=order, skill_id=sid, skill_name=gap.name,
            objective=obj_text,
            milestone=str(llm_step.get("milestone", ""))
                or template_milestone(gap.name),
            resources=[],
            estimated_weeks=weeks,
            subtopics=subtopics,
            roadmap_url=roadmap_url_for(sid),
        ))

    # One deterministic curator pass for the whole plan.
    curated = curate_resources_batch(curate_items)
    for step in steps:
        step.resources = curated.get(step.skill_id, [])

    path = LearningPath(
        target_role=gap_report.target_role, steps=steps,
        total_weeks=round(sum(s.estimated_weeks for s in steps), 1),
        rationale=rationale or "Path ordered by prerequisite topology; priorities from "
                               "market demand share × mastery gap.",
    )
    return path, notes
