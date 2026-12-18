"""Shared rules for study-plan week estimates; the planner and the verifier both use them."""
from dataclasses import dataclass

from ..schemas import GapReport, LearningPath, StudentProfile
from . import catalog
from .taxonomy import load_taxonomy, subtopics_for
from .vectorstore import courses_collection, with_fresh

HOURS_PER_SUBTOPIC = 7.5
WEEKLY_LOAD_SLACK = 1.5
LEVEL_JUMP_MIN_WEEKS = 2.0
COVERAGE_TOP_N = 5
MIN_STEP_WEEKS = 0.5
WEEKS_PER_SUBTOPIC = 0.75  # weeks per curated sub-topic at 10 h/week
BASE_STEP_WEEKS = 8.0
BASE_TOTAL_WEEKS = 40.0


def _scale(hours: int) -> float:
    """Fewer study hours stretch the caps: 1x at 10 h/week or more, 10/h below."""
    return max(1.0, 10 / max(hours, 1))


def max_step_weeks(hours: int) -> float:
    return BASE_STEP_WEEKS * _scale(hours)


def max_total_weeks(hours: int) -> float:
    return BASE_TOTAL_WEEKS * _scale(hours)


def formula_weeks(n_subtopics: int, hours: int) -> float:
    """Deterministic estimate: sub-topic count scaled by study hours, kept inside the step cap."""
    w = round(max(n_subtopics, 1) * WEEKS_PER_SUBTOPIC * 10 / max(hours, 1), 1)
    return min(max(w, MIN_STEP_WEEKS), max_step_weeks(hours))


@dataclass(frozen=True)
class RuleIssue:
    kind: str
    dimension: str  # F feasibility, G groundedness, C coverage, R realism
    skill_id: str | None  # None only for total_weeks
    message: str
    ref: str | None = None  # offending course_id or sub-topic id, for repair


def check_plan(path: LearningPath, gap_report: GapReport, profile: StudentProfile, *,
               set_aside_ids: frozenset[str] = frozenset()) -> list[RuleIssue]:
    """Deterministic FGCR rule checks; no model call, no network."""
    hours = max(profile.hours_per_week, 1)
    out: list[RuleIssue] = []

    def add(kind, dim, skill_id, msg, ref=None):
        out.append(RuleIssue(kind, dim, skill_id, msg, ref))

    taxonomy = load_taxonomy()
    position = {s.skill_id: s.order for s in path.steps}
    rows = with_fresh(courses_collection, lambda c: c.get())
    catalog_skill = dict(zip(rows["ids"], (m["skill_id"] for m in rows["metadatas"])))
    dead = catalog.dead_ids()
    alive_skills = {s for cid, s in catalog_skill.items() if cid not in dead}

    for step in path.steps:
        name, sid = step.skill_name, step.skill_id
        node = taxonomy.get(sid)
        for pre in node.prerequisites if node else []:
            if pre in position and position[pre] > step.order:
                add("prereq_order", "F", sid, f"'{taxonomy[pre].name}' must come before '{name}'.")

        if not step.resources and sid in alive_skills:
            add("no_resources", "G", sid, f"No resources attached for '{name}'.")
        for r in step.resources:
            if r.course_id in dead:
                add("dead_link", "G", sid, f"Resource '{r.title}' for '{name}' has a dead link.", r.course_id)
            elif catalog_skill.get(r.course_id) != sid:
                add("off_catalog", "G", sid,
                    f"Resource '{r.title}' is not a catalog course for '{name}'.", r.course_id)

        curated = {t.id for t in subtopics_for(sid)}
        for t in step.subtopics:
            if t.id not in curated:
                add("bad_subtopic", "G", sid,
                    f"Sub-topic '{t.name}' is not in the curated curriculum for {name}.", t.id)

        weeks = step.estimated_weeks
        if not MIN_STEP_WEEKS <= weeks <= max_step_weeks(hours):
            add("week_range", "R", sid, f"Unrealistic duration for '{name}': {weeks} weeks.")
        if step.subtopics and weeks > 0:
            if len(step.subtopics) * HOURS_PER_SUBTOPIC / weeks > WEEKLY_LOAD_SLACK * hours:
                add("weekly_load", "R", sid,
                    f"'{name}' packs {len(step.subtopics)} sub-topics into {weeks} weeks, too much for {hours} h/week.")
        levels = {t.level for t in step.subtopics}
        if {"beginner", "advanced"} <= levels and weeks < LEVEL_JUMP_MIN_WEEKS:
            add("level_jump", "R", sid, f"'{name}' jumps from beginner to advanced in {weeks} weeks.")

    for g in gap_report.gaps[:COVERAGE_TOP_N]:
        if g.skill_id not in position and g.skill_id not in set_aside_ids:
            add("uncovered_gap", "C", g.skill_id, f"Path misses top-priority gap '{g.name}'.")

    total = round(sum(s.estimated_weeks for s in path.steps), 1)
    if total > max_total_weeks(hours):
        add("total_weeks", "R", None, f"Total {total} weeks exceeds the {max_total_weeks(hours):g}-week horizon.")
    return out
