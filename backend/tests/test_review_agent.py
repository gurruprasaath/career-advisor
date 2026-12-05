"""Review agent: LLM resume feedback, degrading gracefully when the model's
output fails schema validation (chat_json raises ValueError) or Ollama is down."""
from unittest.mock import patch

from app.agents.review_agent import review_resume
from app.core.llm import LLMUnavailable
from app.schemas import ResumeReviewResult


def test_review_resume_returns_result_on_valid_output():
    result = ResumeReviewResult(strengths=["Strong Python skills."], weaknesses=["No cloud experience."],
                                formatting_feedback="Add a summary.", overall_impression="Solid candidate.")
    with patch("app.agents.review_agent.chat_json", return_value=result):
        review, notes = review_resume("resume text", "Data Engineer")

    assert notes == []
    assert review.strengths == ["Strong Python skills."]


def test_review_resume_degrades_gracefully_on_invalid_output():
    with patch("app.agents.review_agent.chat_json", side_effect=ValueError("bad schema")):
        review, notes = review_resume("resume text", "Cybersecurity Analyst")

    assert review is None
    assert len(notes) == 1
    assert "ValueError" not in notes[0]  # no raw exception type leaked to the caller


def test_review_resume_notes_llm_unavailable():
    with patch("app.agents.review_agent.chat_json", side_effect=LLMUnavailable("down")):
        review, notes = review_resume("resume text", "Cybersecurity Analyst")

    assert review is None
    assert "LLM unavailability" in notes[0]
