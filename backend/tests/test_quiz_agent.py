"""Quiz agent: returns schema-validated MCQs as dicts; LLMUnavailable propagates."""
from unittest.mock import patch

import pytest

from app.agents.quiz_agent import generate_quiz
from app.core.llm import LLMUnavailable
from app.llm_schemas import Quiz, QuizQuestion


def test_generate_quiz_returns_validated_questions():
    quiz = Quiz(questions=[
        QuizQuestion(question="What hook manages state in a function component?",
                     options=["useEffect", "useState", "useRef", "useMemo"], correct_index=1),
        QuizQuestion(question="What does JSX compile to?",
                     options=["HTML", "React.createElement calls", "CSS", "JSON"], correct_index=1),
    ])
    with patch("app.agents.quiz_agent.chat_json", return_value=quiz):
        questions = generate_quiz("React", "Build components with hooks")

    assert len(questions) == 2
    assert questions[0]["options"][questions[0]["correct_index"]] == "useState"


def test_llm_unavailable_propagates_as_llmunavailable():
    with patch("app.agents.quiz_agent.chat_json", side_effect=LLMUnavailable("down")):
        with pytest.raises(LLMUnavailable):
            generate_quiz("React", "Build components with hooks")
