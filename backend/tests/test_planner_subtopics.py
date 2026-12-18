"""build_path attaches curated sub-topics + roadmap links and uses them in the
prompt and the fallback week estimate. LLM and resource curation are patched."""
from unittest.mock import patch

from app.agents.planner_agent import build_path
from app.core.plan_rules import WEEKS_PER_SUBTOPIC, formula_weeks, max_step_weeks
from app.core.llm import LLMUnavailable
from app.llm_schemas import PlanDraft, PlanStepDraft
from app.core.taxonomy import roadmap_url_for, select_subtopics
from app.schemas import GapReport, PathResource, SkillGap, StudentProfile, StudentSkill


def _gap(sid, name, current, required):
    return SkillGap(skill_id=sid, name=name, demand_share=0.5, current_level=current,
                    required_level=required, gap_size=1.0, priority=0.5)


GAPS = [_gap("python", "Python", "none", "advanced"), _gap("sql", "SQL", "beginner", "intermediate")]


def _build(hours=10, draft=None):
    profile = StudentProfile(hours_per_week=hours, target_role="Backend Developer")
    report = GapReport(target_role="Backend Developer", gaps=GAPS)
    batch = lambda items, k=2: {i["skill_id"]: [] for i in items}
    with patch("app.agents.planner_agent.curate_resources_batch", side_effect=batch):
        if draft is None:
            with patch("app.agents.planner_agent.chat_json", side_effect=LLMUnavailable("no llm")):
                return build_path(profile, report)
        with patch("app.agents.planner_agent.chat_json", return_value=draft) as cj:
            path, notes = build_path(profile, report)
            return path, notes, cj.call_args.args[0]


def test_steps_carry_selected_subtopics_and_roadmap_url():
    path, _ = _build()
    by_id = {s.skill_id: s for s in path.steps}
    assert by_id["python"].subtopics == select_subtopics("python", "none", "advanced")
    assert by_id["sql"].subtopics == select_subtopics("sql", "beginner", "intermediate")
    assert by_id["python"].roadmap_url == roadmap_url_for("python")
    assert all(s.subtopics for s in path.steps)


def test_fallback_weeks_scale_with_subtopic_count_and_hours():
    path, _ = _build(hours=5)
    for step in path.steps:
        expected = round(len(step.subtopics) * WEEKS_PER_SUBTOPIC * (10 / 5), 1)
        assert step.estimated_weeks == min(max(expected, 0.5), max_step_weeks(5))


def test_prompt_lists_each_steps_subtopics():
    _path, _notes, prompt = _build(draft=PlanDraft(steps=[], rationale="r"))
    for sid, cur, req in (("python", "none", "advanced"), ("sql", "beginner", "intermediate")):
        for t in select_subtopics(sid, cur, req):
            assert t.name in prompt


def test_step_without_subtopics_is_estimated_as_one_subtopic():
    # Unreachable with real data (every skill has 4-8 curated sub-topics); pins
    # the max(n, 1) guard the project chose over a literal zero.
    with patch("app.agents.planner_agent.select_subtopics", return_value=[]):
        path, _ = _build(hours=5)
    assert path.steps
    assert all(s.estimated_weeks == 1.5 and s.subtopics == [] for s in path.steps)


def test_planner_makes_one_batched_curation_call():
    profile = StudentProfile(hours_per_week=10, target_role="Backend Developer")
    report = GapReport(target_role="Backend Developer", gaps=GAPS)
    with patch("app.agents.planner_agent.chat_json", side_effect=LLMUnavailable("x")), \
         patch("app.agents.planner_agent.curate_resources_batch", return_value={}) as cb:
        path, notes = build_path(profile, report)
    assert cb.call_count == 1
    assert {i["skill_id"] for i in cb.call_args.args[0]} == {"python", "sql"}
    assert path.steps and all(s.resources == [] for s in path.steps)
    assert any("WITHOUT the LLM" in n for n in notes)


def test_draft_values_used_unknown_skill_dropped_bad_weeks_replaced():
    draft = PlanDraft(rationale="why", steps=[
        PlanStepDraft(skill_id="python", objective="Obj P", milestone="Mile P", estimated_weeks=3),
        PlanStepDraft(skill_id="sql", objective="Obj S", milestone="Mile S", estimated_weeks=99),
        PlanStepDraft(skill_id="nonsense", objective="x", milestone="y", estimated_weeks=1)])
    path, _, _ = _build(draft=draft)
    by_id = {s.skill_id: s for s in path.steps}
    assert set(by_id) == {"python", "sql"}
    assert by_id["python"].objective == "Obj P" and by_id["python"].estimated_weeks == 3
    assert by_id["sql"].milestone == "Mile S"
    assert by_id["sql"].estimated_weeks != 99 and 0.5 <= by_id["sql"].estimated_weeks <= 8
    assert path.rationale == "why"


def test_plandraft_nulls_coerced_and_bad_step_dropped():
    d = PlanDraft.model_validate({"rationale": None, "steps": [
        {"skill_id": "python", "objective": None, "milestone": None, "estimated_weeks": "x"},
        {"objective": "no id"},
        {"skill_id": "sql", "objective": "ok"}]})
    assert d.rationale == "" and [s.skill_id for s in d.steps] == ["python", "sql"]
    assert d.steps[0].objective == "" and d.steps[0].milestone == "" and d.steps[0].estimated_weeks == 0.0


def test_plan_prompt_asks_for_terse_output():
    from app.agents.planner_agent import PLAN_PROMPT
    assert "at most 15 words" in PLAN_PROMPT and "1-2 sentences" in PLAN_PROMPT
    assert "no other fields" in PLAN_PROMPT


def test_plan_prompt_states_the_hour_scaled_step_cap():
    _p, _n, prompt3 = _build(hours=3, draft=PlanDraft(steps=[], rationale="r"))
    _p, _n, prompt10 = _build(hours=10, draft=PlanDraft(steps=[], rationale="r"))
    assert f"(0.5 to {max_step_weeks(3):g} per skill)" in prompt3 and "0.5 to 8 per skill" not in prompt3
    assert "(0.5 to 8 per skill)" in prompt10


def _one_step_draft(weeks):
    return PlanDraft(rationale="r", steps=[
        PlanStepDraft(skill_id="python", objective="o", milestone="m", estimated_weeks=weeks)])


def test_llm_weeks_cap_scales_with_hours():
    # 25 is under the 3 h/week cap (26.67) and differs from the formula value (20.0), so only a kept draft gives 25
    path, _, _ = _build(hours=3, draft=_one_step_draft(25))
    py = {s.skill_id: s for s in path.steps}["python"]
    assert formula_weeks(len(py.subtopics), 3) != 25 and py.estimated_weeks == 25
    path, _, _ = _build(hours=3, draft=_one_step_draft(30))
    py = {s.skill_id: s for s in path.steps}["python"]
    assert py.estimated_weeks == formula_weeks(len(py.subtopics), 3)


def test_llm_weeks_over_eight_replaced_at_ten_hours():
    path, _, _ = _build(hours=10, draft=_one_step_draft(9))
    py = {s.skill_id: s for s in path.steps}["python"]
    assert py.estimated_weeks == formula_weeks(len(py.subtopics), 10)


def test_build_step_is_deterministic_and_uses_no_llm():
    from app.agents.planner_agent import build_step, template_milestone, template_objective
    gap = _gap("python", "Python", "beginner", "intermediate")
    res = PathResource(course_id="c1", title="Py", provider="p", url="http://x")
    profile = StudentProfile(hours_per_week=5, target_role="Backend Developer")
    with patch("app.agents.planner_agent.chat_json", side_effect=AssertionError("no llm")), \
         patch("app.agents.planner_agent.curate_resources_batch",
               return_value={"python": [res]}):
        step = build_step(gap, profile, order=3)
    subs = select_subtopics("python", "beginner", "intermediate")
    assert step.subtopics == subs
    assert step.estimated_weeks == formula_weeks(len(subs), 5)
    assert step.objective == template_objective(gap, "Backend Developer")
    assert step.milestone == template_milestone("Python")
    assert step.roadmap_url == roadmap_url_for("python")
    assert step.resources == [res] and step.order == 3


def test_depth_score_for_defaults_to_one():
    from app.agents.planner_agent import depth_score_for
    profile = StudentProfile(skills=[StudentSkill(skill_id="sql", name="SQL", depth_score=6)])
    assert depth_score_for(profile, "sql") == 6
    assert depth_score_for(profile, "git") == 1
