"""Deterministic plan repair: fix rule failures in code, set aside what cannot be fixed.

No model call and no network: catalog reads, taxonomy lookups and the formula only."""
from typing import NamedTuple

from ..agents.planner_agent import build_step, depth_score_for
from ..agents.resource_curator_agent import curate_resources_batch
from ..schemas import GapReport, LearningPath, PathStep, SetAsideStep, StudentProfile
from . import catalog
from .plan_rules import (COVERAGE_TOP_N, LEVEL_JUMP_MIN_WEEKS, RuleIssue, check_plan, formula_weeks,
                         max_step_weeks, max_total_weeks)
from .taxonomy import load_taxonomy, prerequisite_order, roadmap_url_for, select_subtopics, subtopics_for
from .vectorstore import courses_collection, with_fresh

MAX_PASSES = 4  # repair, re-check; a fixed point is normally reached in two
RESOURCES_PER_STEP = 2
WEEK_KINDS = ("level_jump", "week_range", "weekly_load")  # first present names the repair
RESOURCE_KINDS = ("dead_link", "no_resources", "off_catalog")


class Repair(NamedTuple):
    kind: str
    skill_id: str | None
    text: str


def _alive_catalog() -> tuple[dict[str, set[str]], int]:
    """skill_id -> alive course ids, and the catalog size."""
    rows = with_fresh(courses_collection, lambda c: c.get())
    dead = catalog.dead_ids()
    alive: dict[str, set[str]] = {}
    for cid, meta in zip(rows["ids"], rows["metadatas"]):
        if cid not in dead:
            alive.setdefault(meta["skill_id"], set()).add(cid)
    return alive, len(rows["ids"])


def repair_path(path: LearningPath, gap_report: GapReport, profile: StudentProfile,
                issues: list[RuleIssue]) -> tuple[LearningPath, list[Repair], list[SetAsideStep]]:
    hours = max(profile.hours_per_week, 1)
    gaps = {g.skill_id: g for g in gap_report.gaps}
    steps: list[PathStep] = sorted((s.model_copy(deep=True) for s in path.steps), key=lambda s: s.order)
    repairs: list[Repair] = []
    set_aside: list[SetAsideStep] = []

    def aside(step: PathStep, reason: str) -> None:
        steps[:] = [s for s in steps if s is not step]
        set_aside.append(SetAsideStep(skill_id=step.skill_id, skill_name=step.skill_name, reason=reason,
                                      roadmap_url=roadmap_url_for(step.skill_id)))

    def current() -> LearningPath:
        for n, s in enumerate(steps, start=1):
            s.order = n
        return path.model_copy(update={"steps": list(steps),
                                       "total_weeks": round(sum(s.estimated_weeks for s in steps), 1)})

    def recheck() -> list[RuleIssue]:
        return check_plan(current(), gap_report, profile,
                          set_aside_ids=frozenset(a.skill_id for a in set_aside))

    for _ in range(MAX_PASSES):
        if not issues:
            break
        mine: dict[str | None, list[RuleIssue]] = {}
        for i in issues:
            mine.setdefault(i.skill_id, []).append(i)

        refill: list[tuple[PathStep, str]] = []
        for step in list(steps):
            sid, name = step.skill_id, step.skill_name
            own = mine.get(sid, [])
            kinds = {i.kind for i in own}

            bad_subs = {i.ref for i in own if i.kind == "bad_subtopic"}
            if bad_subs:
                step.subtopics = [t for t in step.subtopics if t.id not in bad_subs]
                if not step.subtopics:
                    g = gaps.get(sid)
                    step.subtopics = (select_subtopics(sid, g.current_level, g.required_level) if g
                                      else subtopics_for(sid))
                if not step.subtopics:
                    aside(step, f"{name} has no sub-topics in the curated curriculum yet.")
                    continue
                repairs.append(Repair("bad_subtopic", sid,
                                      f"Removed sub-topics from {name} that are not in the curated curriculum."))

            bad_res = {i.ref for i in own if i.kind in ("off_catalog", "dead_link")}
            if bad_res or "no_resources" in kinds:
                step.resources = [r for r in step.resources if r.course_id not in bad_res]
                refill.append((step, next(k for k in RESOURCE_KINDS if k in kinds)))

            week_kind = next((k for k in WEEK_KINDS if k in kinds), None)
            if week_kind:
                weeks = formula_weeks(len(step.subtopics), hours)
                if week_kind == "level_jump":
                    weeks = min(max(weeks, LEVEL_JUMP_MIN_WEEKS), max_step_weeks(hours))
                step.estimated_weeks = weeks
                repairs.append(Repair(week_kind, sid,
                                      f"Set {name} to {weeks:g} weeks to fit {hours} study hours a week."))

        if refill:
            alive, size = _alive_catalog()
            curated = curate_resources_batch(
                [{"skill_id": s.skill_id, "skill_name": s.skill_name,
                  "depth_score": depth_score_for(profile, s.skill_id), "objective": s.objective}
                 for s, _ in refill], k=size)
            for step, kind in refill:
                kept = {r.course_id for r in step.resources}
                extra = [r for r in curated.get(step.skill_id, [])
                         if r.course_id in alive.get(step.skill_id, ()) and r.course_id not in kept]
                step.resources += extra[:max(RESOURCES_PER_STEP - len(step.resources), 0)]
                repairs.append(Repair(kind, step.skill_id,
                                      f"Replaced courses for {step.skill_name} with working catalog courses."
                                      if step.resources else
                                      f"No working catalog course is available for {step.skill_name}; "
                                      f"use its roadmap link instead."))

        for i in issues:
            if (i.kind == "uncovered_gap" and i.skill_id in gaps
                    and all(s.skill_id != i.skill_id for s in steps)):
                built = build_step(gaps[i.skill_id], profile)
                steps.append(built)
                repairs.append(Repair("uncovered_gap", i.skill_id,
                                      f"Added {built.skill_name}, a top-priority gap the plan had missed."))

        for i in issues:
            if i.kind == "prereq_order":
                name = next((s.skill_name for s in steps if s.skill_id == i.skill_id), i.skill_id)
                repairs.append(Repair("prereq_order", i.skill_id,
                                      f"Moved {name} after the skills it builds on."))
        rank = {sid: n for n, sid in enumerate(prerequisite_order([s.skill_id for s in steps]))}
        steps.sort(key=lambda s: rank[s.skill_id])

        cap = max_total_weeks(hours)
        top = {g.skill_id for g in gap_report.gaps[:COVERAGE_TOP_N]}
        priority = {g.skill_id: n for n, g in enumerate(gap_report.gaps)}
        for step in sorted((s for s in steps if s.skill_id not in top),
                           key=lambda s: -priority.get(s.skill_id, len(priority))):
            if round(sum(s.estimated_weeks for s in steps), 1) <= cap:
                break
            aside(step, f"Left out to keep the plan within {cap:g} weeks at {hours} study hours a week; "
                        f"{step.skill_name} is a lower-priority gap.")

        issues = recheck()

    # Safety net: whatever still carries a step-level issue is set aside with its messages.
    stuck: dict[str, list[str]] = {}
    for i in issues:
        if i.skill_id and i.kind != "uncovered_gap":
            stuck.setdefault(i.skill_id, []).append(i.message)
    for step in [s for s in steps if s.skill_id in stuck]:
        aside(step, " ".join(stuck[step.skill_id]))

    taxonomy = load_taxonomy()
    for a in set_aside:
        for s in steps:
            node = taxonomy.get(s.skill_id)
            if node and a.skill_id in node.prerequisites:
                repairs.append(Repair("dependant_note", s.skill_id,
                                      f"{s.skill_name} needs {a.skill_name}, which was set aside; "
                                      f"learn it from its roadmap link first."))
    # one copy of each repair; a set-aside step's repairs no longer describe the plan (its notes on dependants do)
    gone = {a.skill_id for a in set_aside}
    repairs = [r for r in dict.fromkeys(repairs) if r.kind == "dependant_note" or r.skill_id not in gone]
    return current(), repairs, set_aside
