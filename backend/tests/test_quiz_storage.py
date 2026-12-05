"""Task 10: server-stored, idempotent, server-scored quizzes."""
import pytest

from app.core.llm import LLMUnavailable
from app.db import crud, models
from app.llm_schemas import Quiz, QuizQuestion
from tests.api_helpers import make_client, register_and_login

QS = [QuizQuestion(question=f"q{i}", options=["a", "b", "c", "d"], correct_index=i % 4)
      for i in range(4)]  # correct answers: 0,1,2,3


@pytest.fixture
def env(monkeypatch):
    client, Session = make_client(monkeypatch)
    h = register_and_login(client, "quiz@example.com")
    db = Session()
    user = db.query(models.User).filter_by(email="quiz@example.com").one()
    j = crud.create_learning_journey(db, user.id, "Dev")
    step = models.PathStep(journey_id=j.id, order=1, skill_id="react", skill_name="React",
                           objective="o", milestone="m", estimated_weeks=1.0)
    db.add(step)
    db.commit()
    calls = []

    def fake_chat_json(prompt, schema, **kw):
        calls.append(prompt)
        return Quiz(questions=QS)

    monkeypatch.setattr("app.agents.quiz_agent.chat_json", fake_chat_json)
    yield client, Session, h, step.id, calls
    db.close()


def _new(client, h, step_id):
    r = client.post(f"/api/tracker/step/{step_id}/quiz", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_generate_twice_returns_same_open_quiz(env):
    client, _, h, sid, calls = env
    a, b = _new(client, h, sid), _new(client, h, sid)
    assert a["quiz_id"] == b["quiz_id"]
    assert len(calls) == 1
    assert "correct_index" not in str(a)
    assert set(a["questions"][0]) == {"question", "options"}


def test_submit_persists_score_on_quiz_and_step(env):
    client, Session, h, sid, _ = env
    q = _new(client, h, sid)
    r = client.post(f"/api/tracker/quiz/{q['quiz_id']}/submit", headers=h,
                    json={"answers": [0, 1, 2, 0]})  # 3 of 4 right
    assert r.status_code == 200 and r.json() == {"score": 75}
    db = Session()
    step = db.get(models.PathStep, sid)
    quiz = db.get(models.Quiz, q["quiz_id"])
    assert step.quiz_score == 75 and step.status == "in_progress"
    assert quiz.score == 75 and quiz.submitted_at is not None
    assert quiz.prompt_version
    db.close()


def test_second_submit_is_rejected(env):
    client, Session, h, sid, _ = env
    q = _new(client, h, sid)
    url = f"/api/tracker/quiz/{q['quiz_id']}/submit"
    assert client.post(url, headers=h, json={"answers": [0, 1, 2, 3]}).json() == {"score": 100}
    r = client.post(url, headers=h, json={"answers": [3, 3, 3, 3]})
    assert r.status_code == 409
    db = Session()
    assert db.get(models.Quiz, q["quiz_id"]).score == 100
    assert db.get(models.PathStep, sid).quiz_score == 100
    db.close()


def test_new_quiz_after_submit(env):
    client, _, h, sid, calls = env
    q = _new(client, h, sid)
    client.post(f"/api/tracker/quiz/{q['quiz_id']}/submit", headers=h, json={"answers": [0, 0, 0, 0]})
    assert _new(client, h, sid)["quiz_id"] != q["quiz_id"]
    assert len(calls) == 2


def test_wrong_answer_count_is_422(env):
    client, Session, h, sid, _ = env
    q = _new(client, h, sid)
    r = client.post(f"/api/tracker/quiz/{q['quiz_id']}/submit", headers=h, json={"answers": [0]})
    assert r.status_code == 422
    db = Session()
    assert db.get(models.Quiz, q["quiz_id"]).submitted_at is None
    db.close()


def test_out_of_range_answer_counts_wrong(env):
    client, _, h, sid, _ = env
    q = _new(client, h, sid)
    r = client.post(f"/api/tracker/quiz/{q['quiz_id']}/submit", headers=h,
                    json={"answers": [0, 99, -1, 3]})
    assert r.status_code == 200 and r.json() == {"score": 50}


def test_submit_unknown_or_foreign_quiz_is_404(env):
    client, _, h, sid, _ = env
    q = _new(client, h, sid)
    h2 = register_and_login(client, "other@example.com")
    assert client.post(f"/api/tracker/quiz/{q['quiz_id']}/submit", headers=h2,
                       json={"answers": [0, 0, 0, 0]}).status_code == 404
    assert client.post("/api/tracker/quiz/9999/submit", headers=h,
                       json={"answers": [0, 0, 0, 0]}).status_code == 404


def test_progress_rejects_quiz_score_field_and_negative_minutes(env):
    client, Session, h, sid, _ = env
    url = f"/api/tracker/step/{sid}/progress"
    r = client.post(url, headers=h, json={"quiz_score": 100, "confidence_rating": 3})
    assert r.status_code == 200 and r.json()["quiz_score"] is None  # ignored
    db = Session()
    assert db.get(models.PathStep, sid).quiz_score is None
    db.close()
    assert client.post(url, headers=h, json={"minutes_delta": -5}).status_code == 422
    assert client.post(url, headers=h, json={"minutes_delta": 1441}).status_code == 422
    assert client.post(url, headers=h, json={"minutes_delta": 0, "confidence_rating": 4}).status_code == 200


def test_quiz_llm_down_is_502(env, monkeypatch):
    client, Session, h, sid, _ = env

    def boom(*a, **k):
        raise LLMUnavailable("down")

    monkeypatch.setattr("app.agents.quiz_agent.chat_json", boom)
    r = client.post(f"/api/tracker/step/{sid}/quiz", headers=h)
    assert r.status_code == 502
    assert r.json()["detail"] == "Quiz generator unavailable — is Ollama running?"


def test_empty_question_list_is_502_and_nothing_stored(env, monkeypatch):
    client, Session, h, sid, _ = env
    monkeypatch.setattr("app.agents.quiz_agent.chat_json", lambda *a, **k: Quiz(questions=[]))
    r = client.post(f"/api/tracker/step/{sid}/quiz", headers=h)
    assert r.status_code == 502
    assert r.json()["detail"] == "Quiz generator unavailable — is Ollama running?"
    db = Session()
    assert db.query(models.Quiz).count() == 0
    db.close()


def test_stale_quiz_object_cannot_double_submit(env):
    client, Session, h, sid, _ = env
    q = _new(client, h, sid)
    a, b = Session(), Session()
    stale = a.get(models.Quiz, q["quiz_id"])  # loaded while still open
    assert stale.submitted_at is None
    assert crud.submit_quiz(b, b.get(models.Quiz, q["quiz_id"]), [0, 1, 2, 3]) == 100
    with pytest.raises(crud.QuizAlreadySubmitted):
        crud.submit_quiz(a, stale, [3, 3, 3, 3])
    a.close(); b.close()
    s = Session()
    assert s.get(models.Quiz, q["quiz_id"]).score == 100
    assert s.get(models.PathStep, sid).quiz_score == 100
    s.close()


def test_concurrent_first_requests_generate_once(env, monkeypatch):
    import threading
    import time
    client, Session, h, sid, _ = env
    calls = []

    def slow(prompt, schema, **kw):
        calls.append(1)
        time.sleep(0.3)
        return Quiz(questions=QS)

    monkeypatch.setattr("app.agents.quiz_agent.chat_json", slow)
    out = []
    ts = [threading.Thread(target=lambda: out.append(_new(client, h, sid))) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert len(calls) == 1
    assert len(out) == 2 and out[0]["quiz_id"] == out[1]["quiz_id"]
    db = Session()
    assert db.query(models.Quiz).count() == 1
    db.close()
