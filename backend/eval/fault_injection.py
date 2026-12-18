"""Fault injection for the verifier study: break a clean plan in one known way and see whether check_plan names it.

Six fault kinds, each aimed at one rule issue kind (ISSUE_KIND). No model call happens here and importing this
module runs nothing; the study driver compares check_plan before and after `inject`.
"""
import copy
import math
from contextlib import contextmanager
from typing import NamedTuple
from unittest.mock import patch

from app.core import plan_rules
from app.core.plan_rules import (HOURS_PER_SUBTOPIC, LEVEL_JUMP_MIN_WEEKS, MIN_STEP_WEEKS, WEEKLY_LOAD_SLACK,
                                 max_step_weeks)
from app.core.taxonomy import load_taxonomy, subtopics_for
from app.schemas import GapReport, LearningPath, StudentProfile

FAULT_KINDS = ("prereq", "uncovered", "off_catalog", "dead_link", "weekly_load", "level_jump")
ISSUE_KIND = {"prereq": "prereq_order", "uncovered": "uncovered_gap", "off_catalog": "off_catalog",
              "dead_link": "dead_link", "weekly_load": "weekly_load", "level_jump": "level_jump"}


class Injected(NamedTuple):
    path: LearningPath
    skill_id: str  # the step the check should name
    dead_ids: frozenset[str]  # resources to treat as dead while checking (the path itself is unchanged for dead_link)


@contextmanager
def dead_marked(ids: frozenset[str]):
    with patch("app.core.catalog.dead_ids", return_value=set(ids)):
        yield


def _finish(p: LearningPath) -> LearningPath:
    for i, s in enumerate(p.steps):
        s.order = i + 1
    p.total_weeks = round(sum(s.estimated_weeks for s in p.steps), 1)
    return p


def _levels(skill_id: str) -> set[str]:
    return {t.level for t in subtopics_for(skill_id)}


def inject(kind: str, path: LearningPath, gap_report: GapReport, profile: StudentProfile) -> Injected | None:
    """A broken deep copy of `path`, or None when the fault does not apply to this plan."""
    p = copy.deepcopy(path)
    hours = max(profile.hours_per_week, 1)
    if kind == "prereq":
        tax, pos = load_taxonomy(), {s.skill_id: i for i, s in enumerate(p.steps)}
        for i, s in enumerate(p.steps):
            pre = [x for x in (tax[s.skill_id].prerequisites if s.skill_id in tax else []) if pos.get(x, i) < i]
            if pre:
                j = pos[pre[0]]
                p.steps[i], p.steps[j] = p.steps[j], p.steps[i]
                return Injected(_finish(p), s.skill_id, frozenset())
        return None
    if kind == "uncovered":
        top = gap_report.gaps[0].skill_id if gap_report.gaps else None
        if top not in {s.skill_id for s in p.steps}:
            return None
        p.steps = [s for s in p.steps if s.skill_id != top]
        return Injected(_finish(p), top, frozenset())
    if kind == "off_catalog":
        step = next((s for s in p.steps if s.resources), None)
        if step is None:
            return None
        step.resources[0].course_id, step.resources[0].url = "course-9999", "https://example.org/invented"
        return Injected(p, step.skill_id, frozenset())
    if kind == "dead_link":
        # only a resource that is a catalog course of its own step's skill: anything else would already be
        # off_catalog, and the dead rule would hide that issue instead of adding one
        rows = plan_rules.with_fresh(plan_rules.courses_collection, lambda c: c.get())
        owner = dict(zip(rows["ids"], (m["skill_id"] for m in rows["metadatas"])))
        for step in p.steps:
            for r in step.resources:
                if owner.get(r.course_id) == step.skill_id:
                    return Injected(p, step.skill_id, frozenset({r.course_id}))
        return None
    if kind == "weekly_load":
        # the biggest step, preferring one where short weeks do not also read as a beginner-to-advanced jump
        options = []  # (step, weeks) that really overload the step, biggest step first
        for step in sorted((s for s in p.steps if s.subtopics), key=lambda s: -len(s.subtopics)):
            weeks = round(min(max(len(step.subtopics) * HOURS_PER_SUBTOPIC / (3 * hours), MIN_STEP_WEEKS),
                              max_step_weeks(hours)), 2)
            if len(step.subtopics) * HOURS_PER_SUBTOPIC / weeks > WEEKLY_LOAD_SLACK * hours:
                options.append((step, weeks))
        if not options:
            return None
        step, weeks = next((o for o in options if not ({"beginner", "advanced"} <= {t.level for t in o[0].subtopics}
                                                       and o[1] < LEVEL_JUMP_MIN_WEEKS)), options[0])
        step.estimated_weeks = weeks
        return Injected(_finish(p), step.skill_id, frozenset())
    if kind == "level_jump":
        step = next((s for s in p.steps if {"beginner", "advanced"} <= _levels(s.skill_id)), None)
        if step is None:
            return None
        subs = subtopics_for(step.skill_id)
        step.subtopics = [next(t for t in subs if t.level == "beginner"), next(t for t in subs if t.level == "advanced")]
        # one week, or the least that keeps the two sub-topics from also tripping the weekly-load rule
        step.estimated_weeks = min(max(1.0, math.ceil(2 * HOURS_PER_SUBTOPIC / (WEEKLY_LOAD_SLACK * hours) * 10) / 10),
                                   LEVEL_JUMP_MIN_WEEKS - 0.1)
        return Injected(_finish(p), step.skill_id, frozenset())
    raise ValueError(f"unknown fault kind: {kind}")
