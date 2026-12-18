from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from app.core.plan_rules import check_plan, formula_weeks
from app.core.taxonomy import load_taxonomy, prerequisite_order, roadmap_url_for, select_subtopics, subtopics_for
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


def _skill_with_levels():
    from app.core.taxonomy import load_subtopics
    for sid, v in load_subtopics()["skills"].items():
        if {"beginner", "advanced"} <= {t["level"] for t in v["subtopics"]}:
            return sid
    raise AssertionError("no skill with beginner and advanced sub-topics")


@contextmanager
def _env(catalog_rows=None, dead=frozenset(), curator=None):
    """Fake catalog (id -> skill_id) and dead list; the curator returns catalog entries per skill."""
    rows = catalog_rows or {}
    coll = MagicMock()
    coll.get.return_value = {"ids": list(rows), "metadatas": [{"skill_id": s} for s in rows.values()]}

    def fake_curate(items, k=2):
        return {it["skill_id"]: [_res(c) for c, s in rows.items() if s == it["skill_id"]][:k] for it in items}

    cur = curator or fake_curate
    with patch("app.core.plan_rules.courses_collection", return_value=coll), \
         patch("app.core.plan_repair.courses_collection", return_value=coll), \
         patch("app.core.catalog.dead_ids", return_value=set(dead)), \
         patch("app.core.plan_repair.curate_resources_batch", side_effect=cur), \
         patch("app.agents.planner_agent.curate_resources_batch", side_effect=cur):
        yield


def _run(steps, gaps=(), hours=10, **env):
    """check -> repair -> re-check. Returns (path, repairs, set_aside, issues_before, issues_after)."""
    from app.core.plan_repair import repair_path
    path = LearningPath(target_role="R", steps=list(steps),
                        total_weeks=round(sum(s.estimated_weeks for s in steps), 1))
    report = GapReport(target_role="R", gaps=[_gap(g) for g in gaps])
    profile = StudentProfile(hours_per_week=hours, target_role="Backend Developer")
    with _env(**env):
        before = check_plan(path, report, profile)
        out, repairs, aside = repair_path(path, report, profile, before)
        after = check_plan(out, report, profile, set_aside_ids=frozenset(a.skill_id for a in aside))
    return out, repairs, aside, before, after


def _ids(path):
    return [s.skill_id for s in path.steps]


def test_prereq_inversion_is_resorted_and_renumbered():
    out, repairs, aside, before, after = _run([_step(1, "react"), _step(2, "javascript")])
    assert [i.kind for i in before] == ["prereq_order"]
    assert after == [] and aside == []
    assert _ids(out) == ["javascript", "react"] and [s.order for s in out.steps] == [1, 2]
    assert [r.kind for r in repairs] == ["prereq_order"] and "React" in repairs[0].text


def test_off_catalog_resource_replaced_from_catalog():
    out, repairs, aside, before, after = _run([_step(1, "python", resources=["ghost"])],
                                              catalog_rows={"c1": "python", "s1": "sql"})
    assert [i.kind for i in before] == ["off_catalog"]
    assert after == [] and aside == []
    assert [r.course_id for r in out.steps[0].resources] == ["c1"]
    assert any(r.kind == "off_catalog" and "Python" in r.text for r in repairs)


def test_dead_resource_replaced_by_alive_one():
    out, repairs, aside, before, after = _run([_step(1, "python", resources=["old"])],
                                              catalog_rows={"old": "python", "c5": "python"}, dead={"old"})
    assert [i.kind for i in before] == ["dead_link"]
    assert after == [] and aside == []
    assert [r.course_id for r in out.steps[0].resources] == ["c5"]


def test_step_with_no_catalog_alternative_is_kept_without_resources():
    out, repairs, aside, before, after = _run([_step(1, "python", resources=["ghost"])],
                                              catalog_rows={"s1": "sql"}, curator=lambda items, k=2: {})
    assert [i.kind for i in before] == ["off_catalog"]
    assert after == [] and aside == []
    assert _ids(out) == ["python"] and out.steps[0].resources == []
    assert any("Python" in r.text for r in repairs)


def test_skill_whose_only_course_is_dead_is_kept_without_resources():
    out, repairs, aside, before, after = _run([_step(1, "python")],
                                              catalog_rows={"only": "python", "s1": "sql"}, dead={"only"})
    assert before == [] and after == [] and aside == []
    assert _ids(out) == ["python"] and out.steps[0].resources == []


def test_identical_repairs_are_reported_once():
    # rest-api needs javascript and python, both placed after it: two prereq_order issues, one message
    out, repairs, aside, before, after = _run([_step(1, "rest-api"), _step(2, "javascript"), _step(3, "python")])
    assert [i.kind for i in before] == ["prereq_order", "prereq_order"]
    assert after == [] and len(repairs) == len(set(repairs)) == 1


def test_repairs_of_set_aside_steps_are_dropped_but_dependant_notes_kept():
    ids = prerequisite_order(list(load_taxonomy())[:7])
    steps = [_step(i + 1, s, weeks=7.5, subtopics=[]) for i, s in enumerate(ids)]
    steps[6].estimated_weeks = 9.0  # week_range on the step the total-weeks trim sets aside first
    out, repairs, aside, before, after = _run(steps, gaps=ids)
    assert ("week_range", ids[6]) in {(i.kind, i.skill_id) for i in before}
    gone = {a.skill_id for a in aside}
    assert ids[6] in gone and after == []
    assert not [r for r in repairs if r.skill_id in gone and r.kind != "dependant_note"]


def test_invented_subtopic_dropped_and_reselected_when_none_left():
    fake = subtopics_for("python")[0].model_copy(update={"id": "made-up", "name": "Made up"})
    out, repairs, aside, before, after = _run([_step(1, "python", subtopics=[fake])], gaps=["python"])
    assert [i.kind for i in before] == ["bad_subtopic"]
    assert after == [] and aside == []
    assert out.steps[0].subtopics == select_subtopics("python", "none", "intermediate")
    assert any(r.kind == "bad_subtopic" and "Python" in r.text for r in repairs)


def test_uncovered_top_gap_is_built_and_inserted_in_order():
    out, repairs, aside, before, after = _run([_step(1, "python"), _step(2, "react")],
                                              gaps=["python", "javascript", "react"])
    assert [i.kind for i in before] == ["uncovered_gap"]
    assert after == [] and aside == []
    assert _ids(out) == ["python", "javascript", "react"] and [s.order for s in out.steps] == [1, 2, 3]
    built = out.steps[1]
    assert built.skill_name == "JavaScript" and built.roadmap_url == roadmap_url_for("javascript")
    assert "Backend Developer" in built.objective
    assert any(r.kind == "uncovered_gap" and "JavaScript" in r.text for r in repairs)


def test_overloaded_step_gets_formula_weeks():
    out, repairs, aside, before, after = _run([_step(1, "python", weeks=2.0, n=8)])
    assert [i.kind for i in before] == ["weekly_load"]
    assert after == [] and aside == []
    assert out.steps[0].estimated_weeks == formula_weeks(8, 10) and out.total_weeks == formula_weeks(8, 10)


def test_level_jump_step_raised_to_two_weeks():
    sid = _skill_with_levels()
    subs = subtopics_for(sid)
    out, repairs, aside, before, after = _run([_step(1, sid, weeks=1.0, subtopics=[subs[0], subs[-1]])])
    assert [i.kind for i in before] == ["level_jump"]
    assert after == [] and aside == []
    assert out.steps[0].estimated_weeks == 2.0
    assert any(r.kind == "level_jump" for r in repairs)


def test_total_weeks_trims_lowest_priority_non_top5_steps_and_reports_them():
    ids = prerequisite_order(list(load_taxonomy())[:7])
    steps = [_step(i + 1, s, weeks=7.5, subtopics=[]) for i, s in enumerate(ids)]
    out, repairs, aside, before, after = _run(steps, gaps=ids)
    assert [i.kind for i in before] == ["total_weeks"]
    assert after == []
    assert [a.skill_id for a in aside] == [ids[6], ids[5]]  # last gap first
    assert set(ids[:5]) <= set(_ids(out)) and out.total_weeks == 37.5
    for a in aside:
        assert a.skill_name == NAMES.get(a.skill_id, a.skill_id) and a.reason
        assert a.roadmap_url == roadmap_url_for(a.skill_id)


def test_set_aside_skill_leaves_a_note_on_its_dependants():
    others = [s for s in load_taxonomy() if s not in ("javascript", "react")][:4]
    gaps = others + ["react", "javascript"]  # javascript is the 6th gap: not top-5
    ids = prerequisite_order(gaps)
    out, repairs, aside, before, after = _run(
        [_step(i + 1, s, weeks=7.5, subtopics=[]) for i, s in enumerate(ids)], gaps=gaps)
    assert after == [] and [a.skill_id for a in aside] == ["javascript"]
    assert "react" in _ids(out)
    notes = {r.skill_id: r.text for r in repairs if r.kind == "dependant_note"}
    expected = {s for s in _ids(out) if "javascript" in load_taxonomy()[s].prerequisites}
    assert "react" in expected and set(notes) == expected  # every kept dependant, nothing else
    assert all("JavaScript" in t for t in notes.values())


def test_repair_does_not_mutate_input_and_makes_no_model_call():
    from app.core.plan_repair import repair_path
    fake = subtopics_for("python")[0].model_copy(update={"id": "made-up"})
    path = LearningPath(target_role="R", total_weeks=5.0, steps=[
        _step(1, "react", resources=["ghost"]), _step(2, "javascript", weeks=2.0, n=8),
        _step(3, "python", subtopics=[fake])])
    report = GapReport(target_role="R", gaps=[_gap(g) for g in ["python", "sql", "react"]])
    profile = StudentProfile(hours_per_week=10, target_role="Backend Developer")
    snapshot = path.model_dump()
    with _env(catalog_rows={"c1": "react", "c2": "sql"}), \
         patch("app.core.llm._chat", side_effect=AssertionError("model called")):
        issues = check_plan(path, report, profile)
        out, _, aside = repair_path(path, report, profile, issues)
        assert check_plan(out, report, profile, set_aside_ids=frozenset(a.skill_id for a in aside)) == []
    assert path.model_dump() == snapshot
    assert len(issues) >= 4


def test_every_fault_in_the_matrix_ends_with_no_issues():
    lvl = _skill_with_levels()
    skills = prerequisite_order(list(dict.fromkeys(["python", "sql", "javascript", "react", lvl])))
    rows = {f"c-{s}": s for s in skills} | {"c5": "python", "old": "python"}

    def clean():
        return [_step(i + 1, s, resources=[f"c-{s}"]) for i, s in enumerate(skills)]

    def at(steps, sid):
        return next(s for s in steps if s.skill_id == sid)

    def swap(steps):
        a, b = at(steps, "javascript"), at(steps, "react")
        a.order, b.order = b.order, a.order
        return steps

    def drop_top_gap(steps):
        return [s for s in steps if s.skill_id != "sql"]

    def invented(steps):
        at(steps, "python").resources = [_res("ghost")]
        return steps

    def dead_id(steps):
        at(steps, "python").resources = [_res("old")]
        return steps

    def overloaded(steps):
        s = at(steps, "python")
        s.subtopics, s.estimated_weeks = subtopics_for("python")[:8], 2.0
        return steps

    def level_jump(steps):
        s, subs = at(steps, lvl), subtopics_for(lvl)
        s.subtopics, s.estimated_weeks = [subs[0], subs[-1]], 1.0
        return steps

    *_, before, after = _run(clean(), gaps=skills, catalog_rows=rows, dead={"old"})
    assert before == [] and after == []
    for fault in (swap, drop_top_gap, invented, dead_id, overloaded, level_jump):
        out, repairs, aside, before, after = _run(fault(clean()), gaps=skills, catalog_rows=rows, dead={"old"})
        assert before, fault.__name__
        assert after == [] and aside == [], fault.__name__
        assert repairs, fault.__name__


def test_three_hours_per_week_long_steps_are_repaired_not_set_aside():
    long = formula_weeks(5, 3)
    assert long > 12
    steps = [_step(i + 1, s, weeks=long, n=5) for i, s in enumerate(["python", "sql", "javascript"])]
    steps.append(_step(4, "react", weeks=0.25, n=5))  # overloaded and out of range at 3 h/week
    out, repairs, aside, before, after = _run(steps, gaps=["python", "sql", "javascript", "react"], hours=3)
    assert {i.kind for i in before} == {"week_range", "weekly_load"}
    assert after == [] and aside == []
    assert [s.estimated_weeks for s in out.steps[:3]] == [long] * 3
    assert out.steps[3].estimated_weeks == formula_weeks(5, 3)
