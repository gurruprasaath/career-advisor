"""POST /api/advise as a DB-backed background job (spec §3.4)."""
import json
import threading

import pytest

from app import main
from app.core import jobs, versions
from app.core.llm import LLMUnavailable
from app.db import crud, models
from app.schemas import (AdviseRequest, AdvisorResult, GapReport, LearningPath,
                         MarketDemandProfile, PathStep, StudentProfile, StudentSkill)
from tests.api_helpers import make_client, register_and_login

REAL_SUBMIT = jobs.submit
ROLES = ["Backend Developer", "Data Scientist"]


class _Provider:
    def available_roles(self):
        return ROLES


def _result(role: str) -> AdvisorResult:
    return AdvisorResult(
        profile=StudentProfile(target_role=role, skills=[
            StudentSkill(skill_id="python", name="Python", depth_score=4),
            StudentSkill(skill_id="problem-solving", name="Problem Solving & DSA", depth_score=3),
        ]),
        demand=MarketDemandProfile(target_role=role, postings_analysed=12, source="snapshot",
                                   as_of="2026-10-08"),
        gap_report=GapReport(target_role=role),
        path=LearningPath(target_role=role, steps=[
            PathStep(order=1, skill_id="sql", skill_name="SQL", objective="o1"),
            PathStep(order=2, skill_id="docker", skill_name="Docker", objective="o2"),
        ]),
    )


def fake_stream(request, on_event):
    on_event("profile", "2 skills found")
    on_event("market", "12 postings from snapshot as of 2026-10-08")
    on_event("plan", "2 steps drafted")
    return _result(request.target_role)


@pytest.fixture
def env(monkeypatch):
    client, Session = make_client(monkeypatch)
    monkeypatch.setattr(main, "get_job_provider", lambda: _Provider())
    monkeypatch.setattr(jobs, "stream_advisor", fake_stream)
    monkeypatch.setattr(jobs, "explain_competencies", lambda items: {})
    return client, Session


def _body(role="Backend Developer", **kw):
    return {"resume_text": "Python developer who solves LeetCode problems", "target_role": role,
            "hours_per_week": 10, **kw}


def _count(Session, model):
    with Session() as db:
        return db.query(model).count()


def test_no_token_is_401_and_creates_no_job(env):
    client, Session = env
    assert client.post("/api/advise", json=_body()).status_code == 401
    assert _count(Session, models.AdviseJob) == 0


def test_bad_token_is_401(env):
    client, _ = env
    r = client.post("/api/advise", json=_body(), headers={"Authorization": "Bearer nope"})
    assert r.status_code == 401
    assert client.get("/api/advise/jobs/x", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_job_lifecycle_done_with_events_result_and_journey(env, monkeypatch):
    client, Session = env
    seen_items = []

    def fake_explain(items):
        seen_items.extend(items)
        return {"problem-solving": "Solid LeetCode practice backs this up."}

    monkeypatch.setattr(jobs, "explain_competencies", fake_explain)
    monkeypatch.setattr("app.providers.leetcode.depth_for_skill",
                        lambda sid, snap: 6 if sid == "problem-solving" else None)
    h = register_and_login(client, "a@example.com")

    r = client.post("/api/advise", json=_body(), headers=h)
    assert r.status_code == 200, r.text
    post = r.json()
    assert post["status"] == "done" and post["cached"] is False

    view = client.get(f"/api/advise/jobs/{post['job_id']}", headers=h).json()
    assert view["status"] == "done" and view["error"] is None
    assert [e["stage"] for e in view["events"]] == ["profile", "market", "plan"]
    assert view["events"][0]["msg"] == "2 skills found" and view["events"][0]["t"] >= 0
    assert len(view["result"]["path"]["steps"]) == 2
    assert view["journey_id"] is not None

    with Session() as db:
        assert db.query(models.PathStep).filter_by(journey_id=view["journey_id"]).count() == 2
        rows = {r.skill_id: r for r in db.query(models.CompetencyHistory).all()}
    assert set(rows) == {"python", "problem-solving"}
    # only the LeetCode-evidenced skill is batched, and its LLM text replaces the template
    assert [i["skill_id"] for i in seen_items] == ["problem-solving"]
    assert rows["problem-solving"].rationale == "Solid LeetCode practice backs this up."
    assert rows["problem-solving"].leetcode_depth == 6
    assert rows["python"].rationale == "Initial assessment based on resume."


def test_same_input_returns_cached_job_without_new_journey(env, monkeypatch):
    client, Session = env
    calls = []
    monkeypatch.setattr(jobs, "stream_advisor", lambda req, ev: calls.append(1) or fake_stream(req, ev))
    h = register_and_login(client, "a@example.com")
    first = client.post("/api/advise", json=_body(), headers=h).json()
    second = client.post("/api/advise", json=_body(), headers=h).json()
    assert second["cached"] is True and second["job_id"] == first["job_id"]
    assert second["status"] == "done" and second["result"] is not None
    assert len(calls) == 1
    assert _count(Session, models.LearningJourney) == 1
    # a different user with the same input gets their own run
    other = client.post("/api/advise", json=_body(), headers=register_and_login(client, "b@example.com")).json()
    assert other["cached"] is False and other["job_id"] != first["job_id"]


def test_repost_while_running_returns_same_job(env):
    client, Session = env
    h = register_and_login(client, "a@example.com")
    req = AdviseRequest(**_body())
    with Session() as db:
        user = crud.get_user_by_email(db, "a@example.com")
        db.add(models.AdviseJob(id="running-1", user_id=user.id, status="running",
                                input_hash=jobs.input_hash(req, versions.current()),
                                request_json=req.model_dump_json(), events_json="[]",
                                versions_json="{}"))
        db.commit()
    r = client.post("/api/advise", json=_body(), headers=h).json()
    assert r["job_id"] == "running-1" and r["status"] == "running" and r["cached"] is False
    assert _count(Session, models.AdviseJob) == 1


def test_other_users_job_is_404(env):
    client, _ = env
    job_id = client.post("/api/advise", json=_body(),
                         headers=register_and_login(client, "a@example.com")).json()["job_id"]
    hb = register_and_login(client, "b@example.com")
    assert client.get(f"/api/advise/jobs/{job_id}", headers=hb).status_code == 404
    assert client.get("/api/advise/jobs/does-not-exist", headers=hb).status_code == 404


def test_unknown_role_is_422(env):
    client, Session = env
    h = register_and_login(client, "a@example.com")
    assert client.post("/api/advise", json=_body(role="Astronaut"), headers=h).status_code == 422
    assert _count(Session, models.AdviseJob) == 0


def test_hours_out_of_range_is_422(env):
    client, _ = env
    h = register_and_login(client, "a@example.com")
    for hours in (0, 61):
        assert client.post("/api/advise", json=_body(hours_per_week=hours), headers=h).status_code == 422
    assert client.post("/api/advise", json=_body(hours_per_week=60), headers=h).status_code == 200


def test_rejects_oversized_resume(env):
    client, _ = env
    h = register_and_login(client, "a@example.com")
    big = {**_body(), "resume_text": "x" * 20001}
    assert client.post("/api/advise", json=big, headers=h).status_code == 422
    assert client.post("/api/advise", json={**_body(), "resume_text": "   "}, headers=h).status_code == 422


def test_job_fails_readably_when_llm_unavailable(env, monkeypatch):
    client, Session = env

    def down(request, on_event):
        on_event("profile", "starting")
        raise LLMUnavailable("connection refused")

    monkeypatch.setattr(jobs, "stream_advisor", down)
    h = register_and_login(client, "a@example.com")
    view = client.post("/api/advise", json=_body(), headers=h).json()
    assert view["status"] == "failed" and "Ollama" in view["error"]
    assert "connection refused" in view["error"] and view["result"] is None
    assert [e["stage"] for e in view["events"]] == ["profile"]  # progress up to the failure is kept
    # a failed job is never reused: a retry starts a new one
    monkeypatch.setattr(jobs, "stream_advisor", fake_stream)
    retry = client.post("/api/advise", json=_body(), headers=h).json()
    assert retry["job_id"] != view["job_id"] and retry["status"] == "done"


def test_real_graph_fails_and_is_not_cached_when_ollama_down(env, monkeypatch):
    """Every agent degrades on LLMUnavailable, so the real graph never raises;
    the job must still fail (not cache a keyword-scan/template run)."""
    import httpx

    from app.agents import market_agent, resource_curator_agent
    from app.core import graph
    from app.providers.snapshot import SnapshotJobProvider

    client, Session = env
    monkeypatch.setattr(jobs, "stream_advisor", graph.stream_advisor)
    monkeypatch.setattr(market_agent, "get_job_provider", SnapshotJobProvider)
    monkeypatch.setattr(resource_curator_agent, "search_youtube_videos", lambda *a, **k: [])

    def refused(*a, **k):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr("app.core.llm.httpx.post", refused)
    h = register_and_login(client, "a@example.com")
    view = client.post("/api/advise", json=_body(role="Data Scientist"), headers=h).json()
    assert view["status"] == "failed" and "Ollama" in view["error"], view
    assert view["result"] is None and _count(Session, models.LearningJourney) == 0
    retry = client.post("/api/advise", json=_body(role="Data Scientist"), headers=h).json()
    assert retry["job_id"] != view["job_id"] and retry["cached"] is False


def test_job_fails_fast_at_the_next_event_after_a_swallowed_llm_failure(env, monkeypatch):
    import httpx

    from app.core import llm

    client, _ = env
    reached = []

    def degrading(request, on_event):
        try:  # an agent swallows LLMUnavailable and degrades
            llm._chat("p", 0.0, 16)
        except LLMUnavailable:
            pass
        on_event("profile", "keyword scan")
        reached.append("after")  # the job must not keep going for minutes
        return _result(request.target_role)

    monkeypatch.setattr("app.core.llm.httpx.post", lambda *a, **k: (_ for _ in ()).throw(httpx.ConnectError("refused")))
    monkeypatch.setattr(jobs, "stream_advisor", degrading)
    view = client.post("/api/advise", json=_body(),
                       headers=register_and_login(client, "a@example.com")).json()
    assert view["status"] == "failed" and "stopped responding" in view["error"]
    assert "11434" not in view["error"] and "qwen" not in view["error"]  # no internal URL or model
    assert reached == []


@pytest.mark.parametrize("exc, expected", [
    (ValueError("No postings found for role 'X'"), "No postings found for role 'X'"),
    (TimeoutError(), "Analysis took longer than 5 minutes and was stopped."),
    (KeyError("boom"), "Unexpected error: KeyError"),
])
def test_error_messages(env, monkeypatch, exc, expected):
    client, _ = env

    def boom(request, on_event):
        raise exc

    monkeypatch.setattr(jobs, "stream_advisor", boom)
    view = client.post("/api/advise", json=_body(),
                       headers=register_and_login(client, "a@example.com")).json()
    assert view["status"] == "failed" and view["error"] == expected


def test_timeout_is_enforced_in_on_event(env, monkeypatch):
    client, _ = env
    monkeypatch.setattr(jobs, "JOB_TIMEOUT_S", -1)
    view = client.post("/api/advise", json=_body(),
                       headers=register_and_login(client, "a@example.com")).json()
    assert view["status"] == "failed"
    assert view["error"] == "Analysis took longer than 5 minutes and was stopped."


def test_failed_job_writes_no_journey(env, monkeypatch):
    client, Session = env

    def fail_mid_write(db, rows, commit=True):
        raise RuntimeError("disk full")

    # journey and steps are already added when the competency write blows up
    monkeypatch.setattr(jobs.crud, "create_competency_history_batch", fail_mid_write)
    view = client.post("/api/advise", json=_body(),
                       headers=register_and_login(client, "a@example.com")).json()
    assert view["status"] == "failed" and view["journey_id"] is None and view["result"] is None
    assert _count(Session, models.LearningJourney) == 0
    assert _count(Session, models.PathStep) == 0
    assert _count(Session, models.CompetencyHistory) == 0


def test_two_jobs_run_in_order(env, monkeypatch):
    client, Session = env
    monkeypatch.setattr(jobs, "submit", REAL_SUBMIT)
    order = []
    monkeypatch.setattr(jobs, "stream_advisor",
                        lambda req, ev: order.append(req.target_role) or fake_stream(req, ev))
    h = register_and_login(client, "a@example.com")
    # Occupy the single worker so both POSTs return while their jobs are still queued.
    # (Also keeps request and worker threads off the test's one shared in-memory
    # connection at the same time; a sqlite3 commit on it can reset another thread's cursor.)
    hold = threading.Event()
    blocker = jobs._executor.submit(hold.wait, 5)
    a = client.post("/api/advise", json=_body("Backend Developer"), headers=h).json()
    b = client.post("/api/advise", json=_body("Data Scientist"), headers=h).json()
    assert a["status"] == b["status"] == "queued" and order == []
    hold.set()
    blocker.result(timeout=5)
    jobs._executor.submit(lambda: None).result(timeout=10)  # one worker: drains in FIFO order

    assert order == ["Backend Developer", "Data Scientist"]
    with Session() as db:
        for view, role in ((a, "Backend Developer"), (b, "Data Scientist")):
            job = db.get(models.AdviseJob, view["job_id"])
            assert job.status == "done"
            assert json.loads(job.result_json)["path"]["target_role"] == role


def test_fail_interrupted_marks_running_and_queued_failed(env):
    _, Session = env
    with Session() as db:
        db.add(models.User(id=1, email="a@example.com", hashed_password="x"))
        for jid, status in (("q", "queued"), ("r", "running"), ("d", "done"), ("f", "failed")):
            db.add(models.AdviseJob(id=jid, user_id=1, status=status, input_hash=jid,
                                    request_json="{}", events_json="[]", versions_json="{}"))
        db.commit()
        assert jobs.fail_interrupted(db) == 2
    with Session() as db:
        got = {j.id: (j.status, j.error) for j in db.query(models.AdviseJob)}
    assert got["q"] == ("failed", "interrupted by restart") == got["r"]
    assert got["d"][0] == "done" and got["f"] == ("failed", None)


def test_recommendations_use_journey_id_param(env, monkeypatch):
    client, Session = env
    h = register_and_login(client, "a@example.com")
    hb = register_and_login(client, "b@example.com")
    import datetime
    with Session() as db:
        a = crud.get_user_by_email(db, "a@example.com")
        b = crud.get_user_by_email(db, "b@example.com")
        old = models.LearningJourney(user_id=a.id, target_role="Data Scientist",
                                     created_at=datetime.datetime(2026, 1, 1))
        new = models.LearningJourney(user_id=a.id, target_role="Backend Developer",
                                     created_at=datetime.datetime(2026, 6, 1))
        theirs = models.LearningJourney(user_id=b.id, target_role="ML Engineer")
        db.add_all([old, new, theirs])
        db.commit()
        old_id, theirs_id = old.id, theirs.id

    seen = []
    monkeypatch.setattr("app.agents.job_matcher.recommend_jobs",
                        lambda db, uid, journey: seen.append(journey.target_role) or [])
    monkeypatch.setattr("app.agents.interview_agent.generate_interview_tips",
                        lambda role, topics: (main.InterviewTips(role=role), []))

    assert client.get("/api/jobs/recommendations", headers=h).status_code == 200
    assert client.get(f"/api/jobs/recommendations?journey_id={old_id}", headers=h).status_code == 200
    assert seen == ["Backend Developer", "Data Scientist"]
    assert client.get(f"/api/jobs/recommendations?journey_id={theirs_id}", headers=h).status_code == 404
    assert client.get(f"/api/interview-tips?journey_id={old_id}", headers=h).json()["role"] == "Data Scientist"
    assert client.get(f"/api/interview-tips?journey_id={theirs_id}", headers=h).status_code == 404
    assert client.get(f"/api/interview-tips?journey_id={theirs_id}", headers=hb).status_code == 200
