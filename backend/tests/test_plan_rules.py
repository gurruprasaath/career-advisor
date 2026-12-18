import pytest
from app.core.plan_rules import (MIN_STEP_WEEKS, formula_weeks, max_step_weeks, max_total_weeks)

def test_caps_scale_with_hours():
    assert max_step_weeks(10) == 8 and max_step_weeks(20) == 8
    assert max_step_weeks(3) == pytest.approx(80 / 3)
    assert max_total_weeks(10) == 40 and max_total_weeks(3) == pytest.approx(400 / 3)

def test_hours_below_one_count_as_one():
    assert max_step_weeks(0) == max_step_weeks(1) == 80

def test_formula_weeks_values():
    assert formula_weeks(4, 10) == 3.0 and formula_weeks(4, 5) == 6.0
    assert formula_weeks(0, 10) == 0.8  # zero sub-topics count as one: 0.75 rounds to 0.8

def test_formula_weeks_always_fits_the_step_cap():
    for hours in (1, 3, 10, 60):
        for n in range(0, 9):
            assert MIN_STEP_WEEKS <= formula_weeks(n, hours) <= max_step_weeks(hours)


# ---- check_plan ----
from unittest.mock import MagicMock, patch

from app.core.plan_rules import check_plan
from app.core.taxonomy import load_subtopics, load_taxonomy, prerequisite_order, subtopics_for
from app.schemas import GapReport, LearningPath, PathResource, PathStep, SkillGap, StudentProfile

NAMES = {"python": "Python", "sql": "SQL", "javascript": "JavaScript", "react": "React"}


def _res(cid):
    return PathResource(course_id=cid, title=f"Course {cid}", provider="p", url="http://x")


def _step(order, skill, weeks=3.0, n=4, subtopics=None, resources=()):
    return PathStep(order=order, skill_id=skill, skill_name=NAMES.get(skill, skill), objective="o",
                    estimated_weeks=weeks, resources=[_res(c) for c in resources],
                    subtopics=subtopics if subtopics is not None else subtopics_for(skill)[:n])


def _gap(skill):
    return SkillGap(skill_id=skill, name=NAMES.get(skill, skill), demand_share=0.5, current_level="none",
                    required_level="intermediate", gap_size=0.5, priority=0.25)


def _check(steps, gaps=(), hours=10, set_aside=frozenset(), dead=frozenset(), catalog_rows=None):
    rows = catalog_rows or {}
    coll = MagicMock()
    coll.get.return_value = {"ids": list(rows), "metadatas": [{"skill_id": s} for s in rows.values()]}
    path = LearningPath(target_role="R", steps=list(steps),
                        total_weeks=round(sum(s.estimated_weeks for s in steps), 1))
    with patch("app.core.plan_rules.courses_collection", return_value=coll), \
         patch("app.core.catalog.dead_ids", return_value=set(dead)):
        return check_plan(path, GapReport(target_role="R", gaps=[_gap(g) for g in gaps]),
                          StudentProfile(hours_per_week=hours, target_role="R"), set_aside_ids=set_aside)


def _kinds(issues):
    return [i.kind for i in issues]


def _skill_with_levels():
    for sid, v in load_subtopics()["skills"].items():
        if {"beginner", "advanced"} <= {t["level"] for t in v["subtopics"]}:
            return sid
    raise AssertionError("no skill with beginner and advanced sub-topics")


def test_clean_plan_has_no_issues():
    steps = [_step(1, "python", resources=["c1"]), _step(2, "sql", resources=["c2"])]
    assert _check(steps, gaps=["python", "sql"], catalog_rows={"c1": "python", "c2": "sql"}) == []


def test_prereq_inversion_flags_the_dependant():
    issues = _check([_step(1, "react"), _step(2, "javascript")])
    assert _kinds(issues) == ["prereq_order"]
    assert issues[0].skill_id == "react" and "React" in issues[0].message
    assert _check([_step(1, "javascript"), _step(2, "react")]) == []


def test_resource_for_another_skill_is_off_catalog_with_ref():
    issues = _check([_step(1, "python", resources=["c1"])], catalog_rows={"c1": "sql"})
    assert _kinds(issues) == ["off_catalog"]
    assert issues[0].ref == "c1" and issues[0].skill_id == "python" and "Python" in issues[0].message


def test_unknown_resource_is_off_catalog():
    issues = _check([_step(1, "python", resources=["ghost"])], catalog_rows={"c1": "python"})
    assert _kinds(issues) == ["off_catalog"] and issues[0].ref == "ghost"


def test_dead_resource_gets_only_dead_link():
    issues = _check([_step(1, "python", resources=["old"])], dead={"old"}, catalog_rows={"c1": "python"})
    assert _kinds(issues) == ["dead_link"]
    assert issues[0].ref == "old" and "Python" in issues[0].message


def test_skill_without_catalog_courses_is_not_a_no_resources_fault():
    assert _check([_step(1, "python")], catalog_rows={"c1": "sql"}) == []


def test_step_with_no_resources_but_catalog_courses_flags_no_resources():
    issues = _check([_step(1, "python")], catalog_rows={"c1": "python"})
    assert _kinds(issues) == ["no_resources"] and issues[0].skill_id == "python"


def test_invented_subtopic_flags_bad_subtopic_with_ref():
    fake = subtopics_for("python")[0].model_copy(update={"id": "made-up", "name": "Made up"})
    issues = _check([_step(1, "python", subtopics=[fake])])
    assert _kinds(issues) == ["bad_subtopic"] and issues[0].ref == "made-up"


def test_top5_gap_missing_is_uncovered_unless_set_aside():
    steps = [_step(1, "python")]
    issues = _check(steps, gaps=["python", "sql"])
    assert _kinds(issues) == ["uncovered_gap"] and issues[0].skill_id == "sql"
    assert _check(steps, gaps=["python", "sql"], set_aside=frozenset({"sql"})) == []
    # only the top COVERAGE_TOP_N gaps count
    assert _check(steps, gaps=["python", "a", "b", "c", "d", "sql"], set_aside=frozenset("abcd")) == []


def test_week_range_uses_hour_scaled_cap():
    step = _step(1, "python", weeks=12.0, n=6)
    assert _kinds(_check([step], hours=10)) == ["week_range"]
    assert _check([step], hours=3) == []
    assert "week_range" in _kinds(_check([_step(1, "python", weeks=0.25, n=1)]))  # also overloaded, fine


def test_weekly_load_flags_overloaded_step_only():
    assert _kinds(_check([_step(1, "python", weeks=2.0, n=8)])) == ["weekly_load"]
    assert _check([_step(1, "python", weeks=formula_weeks(8, 10), n=8)]) == []


def test_level_jump_needs_both_levels_and_under_two_weeks():
    sid = _skill_with_levels()
    subs = subtopics_for(sid)
    both = [subs[0], subs[-1]]
    assert _kinds(_check([_step(1, sid, weeks=1.0, subtopics=both)])) == ["level_jump"]
    assert _check([_step(1, sid, weeks=2.0, subtopics=both)]) == []
    assert _check([_step(1, sid, weeks=1.0, subtopics=[s for s in subs if s.level == "beginner"][:2])]) == []


def test_total_weeks_cap_scales_with_hours():
    ids = prerequisite_order(list(load_taxonomy())[:6])
    steps = [_step(i + 1, s, weeks=7.5, subtopics=[]) for i, s in enumerate(ids)]
    issues = _check(steps, hours=10)
    assert _kinds(issues) == ["total_weeks"] and issues[0].skill_id is None
    assert _check(steps, hours=3) == []


def test_issue_dimensions_match_the_table():
    sid = _skill_with_levels()
    subs = subtopics_for(sid)
    fake = subs[0].model_copy(update={"id": "made-up"})
    ids = prerequisite_order(list(load_taxonomy())[:6])
    big = [_step(i + 1, s, weeks=7.5, subtopics=[]) for i, s in enumerate(ids)]
    cases = [
        (_check([_step(1, "react"), _step(2, "javascript")]), {"prereq_order": "F"}),
        (_check([_step(1, "python", resources=["ghost", "old"])], dead={"old"}, catalog_rows={"c": "python"}),
         {"off_catalog": "G", "dead_link": "G"}),
        (_check([_step(1, "python", subtopics=[fake])]), {"bad_subtopic": "G"}),
        (_check([_step(1, "python")], catalog_rows={"c": "python"}), {"no_resources": "G"}),
        (_check([_step(1, "python")], gaps=["sql"]), {"uncovered_gap": "C"}),
        (_check([_step(1, "python", weeks=12.0, n=6)]), {"week_range": "R"}),
        (_check([_step(1, "python", weeks=2.0, n=8)]), {"weekly_load": "R"}),
        (_check([_step(1, sid, weeks=1.0, subtopics=[subs[0], subs[-1]])]), {"level_jump": "R"}),
        (_check(big), {"total_weeks": "R"}),
    ]
    seen = set()
    for issues, expected in cases:
        assert {i.kind: i.dimension for i in issues} == expected
        seen |= set(expected)
    assert len(seen) == 10


def test_three_hours_per_week_plan_with_long_steps_is_clean():
    steps = [_step(i + 1, s, weeks=12.0, n=5) for i, s in enumerate(["python", "sql", "javascript"])]
    assert _check(steps, hours=3) == []


def test_skill_with_no_subtopics_and_no_courses_raises_nothing():
    assert "zz-unknown" not in load_subtopics()["skills"]
    assert _check([_step(1, "zz-unknown", weeks=1.0, subtopics=[])]) == []
