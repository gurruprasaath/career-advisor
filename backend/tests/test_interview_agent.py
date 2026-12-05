"""Interview Tips agent: LLM-primary, always degrades to a usable
templated result built from the real gap-skill names — never raises,
never returns nothing. Same pattern as test_competency_agent.py."""
from unittest.mock import patch

from app.agents.interview_agent import generate_interview_tips
from app.core.llm import LLMUnavailable
from app.llm_schemas import InterviewTipsDraft


def test_uses_llm_output_when_valid():
    draft = InterviewTipsDraft(focus_topics=["SIEM", "Incident Response"],
                               common_questions=["Describe a SIEM alert you triaged."],
                               advice="Brush up on log analysis before the interview.")
    with patch("app.agents.interview_agent.chat_json", return_value=draft):
        tips, notes = generate_interview_tips("Cybersecurity Analyst", ["SIEM", "Incident Response"])

    assert notes == []
    assert tips.role == "Cybersecurity Analyst"
    assert tips.common_questions == ["Describe a SIEM alert you triaged."]
    assert tips.advice == "Brush up on log analysis before the interview."


def test_falls_back_to_templated_tips_on_invalid_output():
    with patch("app.agents.interview_agent.chat_json", side_effect=ValueError("bad schema")):
        tips, notes = generate_interview_tips("Data Engineer", ["ETL / Data Pipelines"])

    assert len(notes) == 1
    assert tips.role == "Data Engineer"
    assert "ETL / Data Pipelines" in tips.common_questions[0]
    assert "ETL / Data Pipelines" in tips.advice


def test_falls_back_to_templated_tips_when_llm_unavailable():
    with patch("app.agents.interview_agent.chat_json", side_effect=LLMUnavailable("no llm")):
        tips, notes = generate_interview_tips("Data Engineer", [])

    assert len(notes) == 1
    assert tips.role == "Data Engineer"
    assert tips.common_questions  # never empty, even with no focus topics
    assert "Data Engineer" in tips.advice
