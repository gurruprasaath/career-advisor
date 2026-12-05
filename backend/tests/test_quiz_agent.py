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


def test_quiz_drops_malformed_questions_keeps_good_ones():
    quiz = Quiz.model_validate({"questions": [
        {"question": "Valid one", "options": ["a", "b", "c", "d"], "correct_index": 0},
        {"question": "Three options", "options": ["a", "b", "c"], "correct_index": 0},
        {"question": "", "options": ["a", "b", "c", "d"], "correct_index": 1},
    ]})
    with patch("app.agents.quiz_agent.chat_json", return_value=quiz):
        questions = generate_quiz("React", "Build components with hooks")

    assert [q["question"] for q in questions] == ["Valid one"]


def test_quiz_json_schema_keeps_bounds():
    props = Quiz.model_json_schema()["$defs"]["QuizQuestion"]["properties"]
    assert props["options"]["minItems"] == 4 and props["options"]["maxItems"] == 4
    assert props["correct_index"]["minimum"] == 0 and props["correct_index"]["maximum"] == 3
