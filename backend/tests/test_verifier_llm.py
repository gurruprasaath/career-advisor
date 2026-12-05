"""verify_path: LLM scores are capped by deterministic checks; LLMUnavailable degrades."""
from unittest.mock import patch

from app.agents.verifier_agent import verify_path
from app.core.llm import LLMUnavailable
from app.llm_schemas import Critique
from app.schemas import GapReport, LearningPath, PathStep, StudentProfile


def _inputs():
    path = LearningPath(target_role="Backend Developer", steps=[PathStep(
        skill_id="python", skill_name="Python", order=1, objective="o",
        estimated_weeks=20, resources=[])])
    return path, GapReport(target_role="Backend Developer"), StudentProfile(
        raw_text="x", skills=[], hours_per_week=10, target_role="Backend Developer")


def test_llm_realism_is_capped_by_hard_checks():
    crit = Critique(feasibility=5, groundedness=5, coverage=5, realism=5, issues=[], revision_request="")
    with patch("app.agents.verifier_agent.chat_json", return_value=crit):
        result, notes = verify_path(*_inputs())

    assert result.realism == 2.0  # 20-week step is unrealistic; cap beats LLM's 5
    assert notes == []


def test_llm_unavailable_gives_critique_and_note():
    with patch("app.agents.verifier_agent.chat_json", side_effect=LLMUnavailable("down")):
        result, notes = verify_path(*_inputs())

    assert result.realism == 2.0
    assert "ran WITHOUT the LLM" in notes[0]


def test_critique_scores_are_clamped():
    c = Critique.model_validate({"feasibility": 3, "groundedness": 3, "coverage": 0, "realism": 7,
                                 "issues": [], "revision_request": ""})
    assert c.realism == 5.0 and c.coverage == 1.0


def test_verifier_prompt_gets_compact_path_without_urls_or_subtopics():
    from app.schemas import PathResource, Subtopic
    path, gaps, profile = _inputs()
    step = path.steps[0]
    step.milestone, step.estimated_weeks = "ship a CLI", 3
    step.resources = [PathResource(course_id="c1", title="T", provider="P", url="https://ex.com/c1")]
    step.subtopics = [Subtopic(id="py-syntax", name="Syntax", level="beginner")]
    crit = Critique(feasibility=5, groundedness=5, coverage=5, realism=5, issues=[], revision_request="")
    with patch("app.agents.verifier_agent.chat_json", return_value=crit) as cj:
        verify_path(path, gaps, profile)
    prompt = cj.call_args.args[0]
    path_json = prompt.split("Path:\n", 1)[1].strip()
    assert "https://" not in prompt and "Syntax" not in prompt and "subtopic" not in path_json
    assert "\n" not in path_json and ", " not in path_json and '": ' not in path_json
    for needle in ('"order":1', '"skill_name":"Python"', '"estimated_weeks":3', '"objective":"o"',
                   '"milestone":"ship a CLI"'):
        assert needle in path_json
