"""The independent re-check: eval/metrics.py must flag what the verifier checks without sharing its code."""
from pathlib import Path

import pytest

from app.core.taxonomy import load_subtopics, load_taxonomy, prerequisite_order, subtopics_for
from app.schemas import GapReport, LearningPath, PathResource, PathStep, SkillGap, StudentProfile
from eval import metrics

NAMES = {"python": "Python", "sql": "SQL", "javascript": "JavaScript", "react": "React"}


def _step(order, skill, weeks=3.0, n=4, subtopics=None, resources=()):
    return PathStep(order=order, skill_id=skill, skill_name=NAMES.get(skill, skill), objective="o",
                    estimated_weeks=weeks,
                    resources=[PathResource(course_id=c, title=f"Course {c}", provider="p", url=f"http://x/{c}")
                               for c in resources],
                    subtopics=subtopics if subtopics is not None else subtopics_for(skill)[:n])


def _gap(skill):
    return SkillGap(skill_id=skill, name=skill, demand_share=0.5, current_level="none",
                    required_level="intermediate", gap_size=0.5, priority=0.25)


def _score(steps, gaps=(), hours=10, dead=frozenset(), rows=None, edit=None, **kw):
    rows = rows or {}
    cat = {"ids": set(rows), "urls": {f"http://x/{c}" for c in rows}, "skill_by_id": dict(rows),
           "skill_by_url": {f"http://x/{c}": s for c, s in rows.items()}}
    path = LearningPath(target_role="R", steps=list(steps), total_weeks=round(sum(s.estimated_weeks for s in steps), 1))
    gr = GapReport(target_role="R", gaps=[_gap(g) for g in gaps])
    prof = StudentProfile(hours_per_week=hours, target_role="R")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(metrics, "catalog", lambda: cat)
        mp.setattr("app.core.catalog.dead_ids", lambda: set(dead))
        plan = metrics.plan_from_path(path)
        if edit:
            edit(plan)
        return metrics.score_plan(plan, gr, prof, **kw)


def _skill_with_levels():
    for sid, v in load_subtopics()["skills"].items():
        if {"beginner", "advanced"} <= {t["level"] for t in v["subtopics"]}:
            return sid
    raise AssertionError("no skill with beginner and advanced sub-topics")


def test_constants_equal_the_verifiers():
    from app.core import plan_rules as R
    for name in ("HOURS_PER_SUBTOPIC", "WEEKLY_LOAD_SLACK", "LEVEL_JUMP_MIN_WEEKS", "BASE_STEP_WEEKS",
                 "BASE_TOTAL_WEEKS", "MIN_STEP_WEEKS"):
        assert getattr(metrics, name) == getattr(R, name), name
    for h in (0, 1, 3, 10, 60):
        assert metrics.max_step_weeks(h) == pytest.approx(R.max_step_weeks(h))
        assert metrics.max_total_weeks(h) == pytest.approx(R.max_total_weeks(h))


def test_metrics_does_not_import_the_verifier():
    src = (Path(metrics.__file__)).read_text(encoding="utf-8")
    code = [ln for ln in src.splitlines() if ln.lstrip().startswith(("import ", "from "))]
    assert not [ln for ln in code if "plan_rules" in ln or "plan_repair" in ln]


def test_clean_plan_flags_nothing():
    steps = [_step(1, "python", resources=["c1"]), _step(2, "sql", resources=["c2"])]
    m = _score(steps, gaps=["python", "sql"], rows={"c1": "python", "c2": "sql"})
    assert m["flagged_skills"] == []
    assert (m["subtopics_not_curated"], m["weekly_load_violations"], m["level_jump_violations"],
            m["dead_link_resources"], m["step_week_violations"], m["total_week_violation"]) == (0, 0, 0, 0, 0, False)
    assert m["coverage_top5"] == 1.0 and m["uncovered_gap_skills"] == []


def test_bad_subtopic_is_counted_and_flagged():
    fake = subtopics_for("python")[0].model_copy(update={"id": "made-up", "name": "Made up"})
    m = _score([_step(1, "python", subtopics=[fake])])
    assert m["subtopics_not_curated"] == 1 and m["flagged_skills"] == ["python"]


def test_weekly_load_is_counted_and_flagged():
    m = _score([_step(1, "python", weeks=2.0, n=8)])
    assert m["weekly_load_violations"] == 1 and m["flagged_skills"] == ["python"]
    assert _score([_step(1, "python", weeks=3.0, n=1)])["weekly_load_violations"] == 0


def test_step_without_subtopics_does_not_divide_by_zero():
    m = _score([_step(1, "python", weeks=3.0, subtopics=[])])
    assert m["weekly_load_violations"] == 0 and m["level_jump_violations"] == 0 and m["flagged_skills"] == []


def test_level_jump_is_counted_and_flagged():
    sid = _skill_with_levels()
    subs = subtopics_for(sid)
    both = [subs[0], subs[-1]]
    m = _score([_step(1, sid, weeks=1.0, subtopics=both)])
    assert m["level_jump_violations"] == 1 and sid in m["flagged_skills"]
    assert _score([_step(1, sid, weeks=2.0, subtopics=both)])["level_jump_violations"] == 0


def test_dead_link_is_counted_and_flagged():
    m = _score([_step(1, "python", resources=["old", "c1"])], dead={"old"}, rows={"c1": "python"})
    assert m["dead_link_resources"] == 1 and m["flagged_skills"] == ["python"]


def test_step_week_range_uses_hour_scaled_cap():
    step = _step(1, "python", weeks=12.0, n=6)
    m = _score([step], hours=10)
    assert m["step_week_violations"] == 1 and m["flagged_skills"] == ["python"]
    assert _score([step], hours=3)["step_week_violations"] == 0
    assert _score([step], hours=0)["step_week_violations"] == 0  # hours below 1 count as 1


def test_total_weeks_violation_scales_with_hours():
    ids = prerequisite_order(list(load_taxonomy())[:6])
    steps = [_step(i + 1, s, weeks=7.5, subtopics=[]) for i, s in enumerate(ids)]
    assert _score(steps, hours=10)["total_week_violation"] is True
    assert _score(steps, hours=3)["total_week_violation"] is False


def test_prereq_order_violation_flags_the_dependant():
    m = _score([_step(1, "react"), _step(2, "javascript")])
    assert m["prereq_violations"] == 1 and m["flagged_skills"] == ["react"]
    assert _score([_step(1, "javascript"), _step(2, "react")])["flagged_skills"] == []


def test_off_catalog_and_missing_resources_flag_the_step():
    assert _score([_step(1, "python", resources=["c1"])], rows={"c1": "sql"})["flagged_skills"] == ["python"]
    assert _score([_step(1, "python", resources=["ghost"])], rows={"c1": "python"})["flagged_skills"] == ["python"]
    assert _score([_step(1, "python")], rows={"c1": "python"})["flagged_skills"] == ["python"]  # no_resources
    assert _score([_step(1, "python")], rows={"c1": "sql"})["flagged_skills"] == []  # nothing in catalog to attach


def test_skill_whose_only_course_is_dead_needs_no_resources():
    m = _score([_step(1, "python")], rows={"only": "python", "s1": "sql"}, dead={"only"})
    assert m["flagged_skills"] == []


def test_set_aside_gap_is_not_counted_as_uncovered():
    steps = [_step(1, "python", resources=["c1"])]
    kw = dict(gaps=["python", "sql"], rows={"c1": "python"})
    base = _score(steps, **kw)
    assert base["coverage_top5"] == 0.5 and base["uncovered_gap_skills"] == ["sql"]
    assert base["coverage_after_set_aside"] == 0.5
    aside = _score(steps, set_aside_ids=frozenset({"sql"}), **kw)
    assert aside["coverage_top5"] == 0.5 and aside["coverage_after_set_aside"] == 1.0
    assert aside["uncovered_gap_skills"] == []


def test_resource_with_unknown_id_is_off_catalog_even_if_its_url_matches():
    def stale_id(plan):
        plan["steps"][0]["resources"][0]["id"] = "stale"  # url still points at the right-skill catalog row

    m = _score([_step(1, "python", resources=["c1"])], rows={"c1": "python"}, edit=stale_id)
    assert m["resources_right_skill"] == 0 and m["resources_in_catalog"] == 0
    assert m["flagged_skills"] == ["python"]


def test_resource_without_an_id_falls_back_to_its_url():
    def no_id(plan):
        plan["steps"][0]["resources"][0]["id"] = None

    m = _score([_step(1, "python", resources=["c1"])], rows={"c1": "python"}, edit=no_id)
    assert m["resources_right_skill"] == 1 and m["flagged_skills"] == []
