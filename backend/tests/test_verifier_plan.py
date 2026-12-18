"""verify_plan: rules -> repair -> advisory critique of the delivered plan."""
import json
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from app.agents import verifier_agent as va
from app.core.llm import LLMUnavailable
from app.core.plan_rules import check_plan
from app.core.taxonomy import subtopics_for
from app.llm_schemas import Critique
from app.schemas import (AdvisorResult, GapReport, LearningPath, MarketDemandProfile, PathResource, PathStep,
                         SkillGap, StudentProfile)

NAMES = {"python": "Python", "javascript": "JavaScript", "react": "React"}
GOOD = Critique(feasibility=5, groundedness=5, coverage=5, realism=5, issues=[], revision_request="")


def _res(cid):
    return PathResource(course_id=cid, title=f"Course {cid}", provider="p", url="http://x")


def _step(order, skill, weeks=3.0, resources=()):
    return PathStep(order=order, skill_id=skill, skill_name=NAMES[skill], objective="o", estimated_weeks=weeks,
                    resources=[_res(c) for c in resources], subtopics=subtopics_for(skill)[:4])


def _path(steps):
    return LearningPath(target_role="R", steps=list(steps), total_weeks=round(sum(s.estimated_weeks for s in steps), 1))


def _gap(skill):
    return SkillGap(skill_id=skill, name=NAMES[skill], demand_share=0.5, current_level="none",
                    required_level="intermediate", gap_size=0.5, priority=0.25)


PROFILE = StudentProfile(hours_per_week=10, target_role="Backend Developer")
ROWS = {"c-py": "python", "c-js": "javascript", "c-re": "react"}


@contextmanager
def _env():
    coll = MagicMock()
    coll.get.return_value = {"ids": list(ROWS), "metadatas": [{"skill_id": s} for s in ROWS.values()]}

    def curate(items, k=2):
        return {it["skill_id"]: [_res(c) for c, s in ROWS.items() if s == it["skill_id"]][:k] for it in items}

    with patch("app.core.plan_rules.courses_collection", return_value=coll), \
         patch("app.core.plan_repair.courses_collection", return_value=coll), \
         patch("app.core.catalog.dead_ids", return_value=set()), \
         patch("app.core.plan_repair.curate_resources_batch", side_effect=curate), \
         patch("app.agents.planner_agent.curate_resources_batch", side_effect=curate):
        yield


def _report(*skills):
    return GapReport(target_role="R", gaps=[_gap(s) for s in skills])


def _week_fault_plan():
    return _path([_step(1, "python", weeks=20.0, resources=["c-py"])])


def test_enforce_rules_delivers_a_plan_with_no_rule_issues():
    path = _path([_step(1, "react", resources=["ghost"]), _step(2, "javascript", resources=["c-js"])])
    with _env(), patch("app.agents.verifier_agent.chat_json") as cj:
        out = va.enforce_rules(path, _report(), PROFILE)
        assert check_plan(out.path, _report(), PROFILE) == []
    assert {i.kind for i in out.issues_before} >= {"prereq_order", "off_catalog"}
    assert out.repairs and out.set_aside == []
    assert [s.skill_id for s in out.path.steps] == ["javascript", "react"]
    cj.assert_not_called()


def test_scores_are_raw_advice_not_capped():
    with _env(), patch("app.agents.verifier_agent.chat_json", return_value=GOOD):
        out = va.verify_plan(_week_fault_plan(), _report(), PROFILE)
    assert out.critique.realism == 5.0 and out.critique.passed is True
    assert out.repairs and not out.advisory_low


def test_passed_is_derived_from_final_recheck():
    path = _week_fault_plan()
    with _env(), patch("app.agents.verifier_agent.repair_path", return_value=(path, [], [])), \
         patch("app.agents.verifier_agent.chat_json", return_value=GOOD):
        out = va.verify_plan(path, _report(), PROFILE)
    assert out.critique.passed is False


def test_llm_unavailable_scores_five_and_notes():
    with _env(), patch("app.agents.verifier_agent.chat_json", side_effect=LLMUnavailable("down")):
        out = va.verify_plan(_week_fault_plan(), _report(), PROFILE)
    c = out.critique
    assert (c.feasibility, c.groundedness, c.coverage, c.realism) == (5.0, 5.0, 5.0, 5.0)
    assert any("WITHOUT the LLM" in n for n in out.notes)
    assert out.repairs and c.passed is True


def test_advisory_low_requests_a_revision():
    low = Critique(feasibility=3, groundedness=3, coverage=3, realism=3, issues=["x"], revision_request="redo")
    with _env(), patch("app.agents.verifier_agent.chat_json", return_value=low):
        out = va.verify_plan(_week_fault_plan(), _report(), PROFILE)
    assert out.advisory_low is True
    assert out.critique.revision_request == "redo" and out.critique.issues == ["x"]
    assert out.critique.passed is True  # advice never decides passed


def test_full_view_prompt_has_resource_titles_subtopic_levels_and_model_is_forwarded():
    step = _step(1, "python", resources=["c-py"])
    path, sub = _path([step]), step.subtopics[0]
    with patch("app.agents.verifier_agent.chat_json", return_value=GOOD) as cj:
        crit, notes = va.advisory_critique(path, _report("python"), PROFILE, full_view=True, model="gemma3:12b")
        full = cj.call_args.args[0]
        assert cj.call_args.kwargs["model"] == "gemma3:12b"
        va.advisory_critique(path, _report("python"), PROFILE)
        compact = cj.call_args.args[0]
    assert crit == GOOD and notes == []
    assert "Course c-py" in full and f"{sub.name} ({sub.level})" in full
    assert "Course c-py" not in compact and f"{sub.name} ({sub.level})" not in compact
    assert cj.call_args.kwargs.get("model") is None


def test_empty_path_verifies_clean_without_error():
    with _env(), patch("app.agents.verifier_agent.chat_json", return_value=GOOD):
        out = va.verify_plan(_path([]), _report(), PROFILE)
    assert out.critique.passed is True and out.repairs == [] and out.set_aside == []


def test_old_cached_result_without_new_fields_still_loads():
    full = AdvisorResult(profile=PROFILE, demand=MarketDemandProfile(target_role="R", postings_analysed=0),
                         gap_report=_report())
    data = full.model_dump(mode="json")
    assert "repairs" in data and "set_aside" in data  # the new fields exist...
    del data["repairs"], data["set_aside"]
    old = AdvisorResult.model_validate_json(json.dumps(data))  # ...and an old payload without them loads
    assert old.repairs == [] and old.set_aside == []


def test_critique_scores_are_clamped():
    c = Critique.model_validate({"feasibility": 3, "groundedness": 3, "coverage": 0, "realism": 7,
                                 "issues": [], "revision_request": ""})
    assert c.realism == 5.0 and c.coverage == 1.0


def test_verifier_prompt_gets_compact_path_without_urls_or_subtopics():
    step = _step(1, "python", weeks=3.0, resources=["c-py"])
    step.milestone = "ship a CLI"
    with patch("app.agents.verifier_agent.chat_json", return_value=GOOD) as cj:
        va.advisory_critique(_path([step]), _report("python"), PROFILE)
    prompt = cj.call_args.args[0]
    path_json = prompt.split("Path:\n", 1)[1].strip()
    assert "http" not in prompt and step.subtopics[0].name not in prompt and "subtopic" not in path_json
    assert "\n" not in path_json and ", " not in path_json and '": ' not in path_json
    for needle in ('"order":1', '"skill_name":"Python"', '"estimated_weeks":3.0', '"objective":"o"',
                   '"milestone":"ship a CLI"'):
        assert needle in path_json
