from unittest.mock import MagicMock, patch

import pytest

from app.core.plan_rules import HOURS_PER_SUBTOPIC, MIN_STEP_WEEKS, check_plan, formula_weeks, max_step_weeks
from app.core.taxonomy import subtopics_for
from app.schemas import GapReport, LearningPath, PathResource, PathStep, SkillGap, StudentProfile
from eval.fault_injection import FAULT_KINDS, ISSUE_KIND, dead_marked, inject

NAMES = {"javascript": "JavaScript", "react": "React", "python": "Python", "sql": "SQL"}
HOURS = 10
CATALOG = {"c-js": "javascript", "c-re": "react", "c-py": "python", "c-sql": "sql"}
# (skill, sub-topics): weeks come from the planner's formula, so the clean plan trips no rule; "sql" has the most
PLAN = [("javascript", 4), ("react", 4), ("python", 4), ("sql", 6)]


def _gap(skill, priority):
    return SkillGap(skill_id=skill, name=NAMES[skill], demand_share=0.5, current_level="none",
                    required_level="intermediate", gap_size=0.5, priority=priority)


def _clean(hours=HOURS):
    steps = []
    for i, (sid, n) in enumerate(PLAN):
        cid = next(c for c, s in CATALOG.items() if s == sid)
        steps.append(PathStep(order=i + 1, skill_id=sid, skill_name=NAMES[sid], objective="o", estimated_weeks=formula_weeks(n, hours),
                              resources=[PathResource(course_id=cid, title=f"Course {cid}", provider="p", url="http://x")],
                              subtopics=subtopics_for(sid)[:n]))
    path = LearningPath(target_role="R", steps=steps, total_weeks=round(sum(s.estimated_weeks for s in steps), 1))
    gaps = GapReport(target_role="R", gaps=[_gap("react", 0.5), _gap("sql", 0.4)])
    return path, gaps, StudentProfile(hours_per_week=hours, target_role="R")


def _coll(rows):
    coll = MagicMock()
    coll.get.return_value = {"ids": list(rows), "metadatas": [{"skill_id": s} for s in rows.values()]}
    return coll


@pytest.fixture(autouse=True)
def _catalog():
    with patch("app.core.plan_rules.courses_collection", return_value=_coll(CATALOG)):
        yield


def _check(path, gaps, profile, dead=frozenset()):
    with dead_marked(dead):
        return check_plan(path, gaps, profile)


def _pairs(issues):
    return {(i.kind, i.skill_id) for i in issues}


def test_the_hand_built_plan_is_clean():
    path, gaps, prof = _clean()
    assert _check(path, gaps, prof) == []


@pytest.mark.parametrize("kind", FAULT_KINDS)
def test_each_fault_is_injected_and_detected(kind):
    path, gaps, prof = _clean()
    before = path.model_dump()
    inj = inject(kind, path, gaps, prof)
    assert inj is not None
    assert path.model_dump() == before  # the input path is never mutated
    found = _pairs(_check(inj.path, gaps, prof, inj.dead_ids))
    assert (ISSUE_KIND[kind], inj.skill_id) in found
    assert (ISSUE_KIND[kind], inj.skill_id) not in _pairs(_check(path, gaps, prof))


def test_dead_link_injects_only_dead_link():
    path, gaps, prof = _clean()
    inj = inject("dead_link", path, gaps, prof)
    assert inj.path.model_dump() == path.model_dump() and len(inj.dead_ids) == 1
    assert {i.kind for i in _check(inj.path, gaps, prof, inj.dead_ids)} == {"dead_link"}


def test_dead_link_skips_resources_that_are_not_same_skill_catalog_courses():
    path, gaps, prof = _clean()
    first = path.steps[0]
    first.resources = [PathResource(course_id="ghost", title="g", provider="p", url="http://x"),
                       PathResource(course_id="c-sql", title="other skill", provider="p", url="http://x"),
                       *first.resources]
    inj = inject("dead_link", path, gaps, prof)
    assert inj.dead_ids == {"c-js"} and inj.skill_id == "javascript"
    kinds = [i.kind for i in _check(inj.path, gaps, prof, inj.dead_ids)]
    assert sorted(kinds) == ["dead_link", "off_catalog", "off_catalog"]  # the clean off_catalog issues survive


def test_dead_link_is_none_without_a_same_skill_catalog_resource():
    path, gaps, prof = _clean()
    for s in path.steps:
        s.resources = [PathResource(course_id="ghost", title="g", provider="p", url="http://x"),
                       PathResource(course_id="c-sql" if s.skill_id != "sql" else "c-py", title="o", provider="p", url="http://x")]
    assert inject("dead_link", path, gaps, prof) is None


@pytest.mark.parametrize("kind", ["prereq", "uncovered", "off_catalog", "weekly_load", "level_jump"])
def test_other_faults_trip_only_their_own_kind(kind):
    path, gaps, prof = _clean()
    inj = inject(kind, path, gaps, prof)
    assert {i.kind for i in _check(inj.path, gaps, prof, inj.dead_ids)} == {ISSUE_KIND[kind]}


def test_inapplicable_fault_returns_none():
    path, gaps, prof = _clean()
    one = path.model_copy(update={"steps": [path.steps[2]]})  # python alone: no prerequisite pair
    assert inject("prereq", one, gaps, prof) is None
    assert inject("uncovered", one, GapReport(target_role="R", gaps=[_gap("react", 0.5)]), prof) is None
    bare = one.model_copy(deep=True)
    bare.steps[0].resources = []
    assert inject("off_catalog", bare, gaps, prof) is None and inject("dead_link", bare, gaps, prof) is None


@pytest.mark.parametrize("hours", [4, 10, 12])
def test_weekly_load_is_about_three_times_hours(hours):
    path, gaps, prof = _clean(hours)
    inj = inject("weekly_load", path, gaps, prof)
    step = next(s for s in inj.path.steps if s.skill_id == inj.skill_id)
    assert len(step.subtopics) == max(len(s.subtopics) for s in path.steps)
    assert MIN_STEP_WEEKS <= step.estimated_weeks <= max_step_weeks(hours)
    load = len(step.subtopics) * HOURS_PER_SUBTOPIC / step.estimated_weeks
    assert load == pytest.approx(3 * hours, rel=0.15)
    assert inj.path.total_weeks == round(sum(s.estimated_weeks for s in inj.path.steps), 1)


@pytest.mark.parametrize("hours", [6, 8, 10, 20])
def test_level_jump_is_one_week_not_overloaded(hours):
    path, gaps, prof = _clean(hours)
    inj = inject("level_jump", path, gaps, prof)
    assert {i.kind for i in _check(inj.path, gaps, prof)} == {"level_jump"}


def test_profiles_has_five_distinct_resumes():
    from eval.profiles import PROFILES
    assert len(PROFILES) == 5 and "backend_beginner" in PROFILES
    assert len({p["resume"] for p in PROFILES.values()}) == 5
    assert all({"education", "hours_per_week", "resume"} <= set(p) for p in PROFILES.values())


def test_judge_model_constant():
    from eval.common import JUDGE_MODEL
    assert JUDGE_MODEL == "gemma3:12b"
