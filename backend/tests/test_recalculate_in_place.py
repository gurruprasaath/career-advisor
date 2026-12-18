"""Recalculate merges the new plan into existing steps in place (spec 3.6)."""
import json
from unittest.mock import patch

import pytest

from app.db import crud, models
from app.agents.verifier_agent import VerifyOutcome
from app.schemas import FGCRCritique, LearningPath, PathStep, SetAsideStep
from tests.api_helpers import make_client, register_and_login


def _db():
    from app.db import database
    engine = database.create_engine("sqlite:///:memory:")
    models.Base.metadata.create_all(bind=engine)
    db = database.sessionmaker(bind=engine)()
    user = models.User(email="inplace@example.com", hashed_password="x")
    db.add(user)
    db.commit()
    db.refresh(user)
    journey = crud.create_learning_journey(db, user.id, "Backend Developer")
    return db, user, journey


def _step(db, journey, order, skill_id, **kw):
    s = models.PathStep(journey_id=journey.id, order=order, skill_id=skill_id,
                        skill_name=skill_id.title(), objective="old", milestone="old", **kw)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


def _new(skill_id, objective="new"):
    return PathStep(order=1, skill_id=skill_id, skill_name=skill_id.title(),
                    objective=objective, milestone="new-ms", estimated_weeks=2.5,
                    roadmap_url="http://r")


def _quiz(db, step, user, submitted=False):
    import datetime
    q = models.Quiz(step_id=step.id, user_id=user.id, questions_json="[]", prompt_version="v",
                    submitted_at=datetime.datetime.utcnow() if submitted else None)
    db.add(q)
    db.commit()
    return q


def test_matched_step_keeps_id_time_and_scores():
    db, user, j = _db()
    s = _step(db, j, 1, "python", status="in_progress", quiz_score=60,
              confidence_rating=3, time_spent_minutes=90)
    crud.apply_replan(db, j, [_new("python", "fresh")])
    db.commit()
    db.refresh(s)
    assert db.query(models.PathStep).count() == 1
    assert (s.quiz_score, s.confidence_rating, s.time_spent_minutes) == (60, 3, 90)
    assert (s.objective, s.milestone, s.estimated_weeks, s.roadmap_url) == ("fresh", "new-ms", 2.5, "http://r")
    assert s.status == "in_progress"


def test_struggling_becomes_in_progress():
    db, user, j = _db()
    s = _step(db, j, 1, "python", status="struggling", quiz_score=40)
    crud.apply_replan(db, j, [_new("python")])
    db.commit()
    db.refresh(s)
    assert s.status == "in_progress"


def test_unmatched_remaining_deleted_with_open_quiz():
    db, user, j = _db()
    gone = _step(db, j, 1, "java")
    _quiz(db, gone, user)
    keep = _step(db, j, 2, "python")
    crud.apply_replan(db, j, [_new("python")])
    db.commit()
    assert [s.skill_id for s in db.query(models.PathStep).all()] == ["python"]
    assert db.query(models.Quiz).count() == 0
    assert keep.id is not None


def test_matched_step_open_quiz_deleted_submitted_kept():
    db, user, j = _db()
    s = _step(db, j, 1, "python")
    _quiz(db, s, user, submitted=False)
    _quiz(db, s, user, submitted=True)
    crud.apply_replan(db, j, [_new("python")])
    db.commit()
    rows = db.query(models.Quiz).all()
    assert len(rows) == 1 and rows[0].submitted_at is not None


def test_new_skill_inserted_pending_after_completed_orders():
    db, user, j = _db()
    _step(db, j, 1, "git", status="completed")
    _step(db, j, 2, "python")
    crud.apply_replan(db, j, [_new("docker"), _new("python")])
    db.commit()
    rows = {s.skill_id: s for s in db.query(models.PathStep).all()}
    assert rows["docker"].status == "pending" and rows["docker"].order == 2
    assert rows["python"].order == 3
    assert json.loads(rows["docker"].resources_json) == []
    assert rows["git"].order == 1


def test_replan_ignores_duplicates_and_completed():
    db, user, j = _db()
    done = _step(db, j, 1, "git", status="completed")
    _step(db, j, 2, "python")
    crud.apply_replan(db, j, [_new("git", "x"), _new("python", "first"), _new("python", "second")])
    db.commit()
    db.refresh(done)
    assert done.objective == "old" and done.order == 1
    rows = db.query(models.PathStep).filter(models.PathStep.skill_id == "python").all()
    assert len(rows) == 1 and rows[0].objective == "first"
    assert db.query(models.PathStep).count() == 2


GAP = {"target_role": "Backend Developer", "strengths": [], "gaps": [
    {"skill_id": "python", "name": "Python", "demand_share": 0.5, "current_level": "beginner",
     "required_level": "advanced", "gap_size": 2.0, "priority": 1.0}]}


def _endpoint_setup(monkeypatch):
    client, Session = make_client(monkeypatch)
    headers = register_and_login(client, "ep@example.com")
    db = Session()
    user = db.query(models.User).first()
    j = crud.create_learning_journey(db, user.id, "Backend Developer",
                                     gap_report_json=json.dumps(GAP))
    step = _step(db, j, 1, "python", status="struggling", quiz_score=40, confidence_rating=2)
    return client, Session, headers, j.id, step.id


def _outcome(path, set_aside=(), score=5):
    crit = FGCRCritique(feasibility=score, groundedness=score, coverage=score, realism=score, passed=True)
    return VerifyOutcome(path, crit, [], [], list(set_aside))


def _patches(explain=None):
    path = LearningPath(target_role="Backend Developer", steps=[_new("python", "replanned")])
    return (patch("app.agents.planner_agent.build_path", return_value=(path, [])),
            patch("app.agents.verifier_agent.verify_plan", return_value=_outcome(path)),
            patch("app.agents.competency_agent.explain_competencies",
                  return_value=explain or {}))


def test_endpoint_commits_history_and_steps_together(monkeypatch):
    client, Session, headers, jid, sid = _endpoint_setup(monkeypatch)
    p1, p2, p3 = _patches()
    with p1, p2, p3, patch("app.db.crud.apply_replan", side_effect=RuntimeError("boom")):
        with pytest.raises(RuntimeError):
            client.post(f"/api/tracker/journey/{jid}/recalculate", headers=headers)
    db = Session()
    assert db.query(models.CompetencyHistory).count() == 0
    assert db.get(models.PathStep, sid).objective == "old"

    p1, p2, p3 = _patches()
    with p1, p2, p3:
        r = client.post(f"/api/tracker/journey/{jid}/recalculate", headers=headers)
    assert r.status_code == 200, r.text
    db = Session()
    assert db.query(models.CompetencyHistory).count() == 1
    step = db.get(models.PathStep, sid)
    assert step.objective == "replanned" and step.status == "in_progress"


def test_rationale_override_stored_in_history(monkeypatch):
    client, Session, headers, jid, sid = _endpoint_setup(monkeypatch)
    p1, p2, p3 = _patches(explain={"python": "LLM wrote this."})
    with p1, p2, p3:
        r = client.post(f"/api/tracker/journey/{jid}/recalculate", headers=headers)
    assert r.status_code == 200, r.text
    row = Session().query(models.CompetencyHistory).one()
    assert row.rationale == "LLM wrote this."


def test_explain_not_called_when_replan_empty(monkeypatch):
    client, Session, headers, jid, sid = _endpoint_setup(monkeypatch)
    empty = LearningPath(target_role="Backend Developer", steps=[])
    with patch("app.agents.planner_agent.build_path", return_value=(empty, [])), \
         patch("app.agents.verifier_agent.verify_plan", return_value=_outcome(empty)), \
         patch("app.agents.competency_agent.explain_competencies") as ex:
        r = client.post(f"/api/tracker/journey/{jid}/recalculate", headers=headers)
    assert r.status_code == 502
    ex.assert_not_called()


def test_duplicate_remaining_skill_rows_collapse_to_first():
    db, user, j = _db()
    first = _step(db, j, 1, "python", quiz_score=55)
    dup = _step(db, j, 2, "python")
    crud.apply_replan(db, j, [_new("python", "fresh")])
    db.commit()
    rows = db.query(models.PathStep).all()
    assert [r.id for r in rows] == [first.id]
    assert rows[0].objective == "fresh" and rows[0].quiz_score == 55
    assert db.get(models.PathStep, dup.id) is None


def test_all_skipped_plan_returns_502_and_leaves_steps_unchanged(monkeypatch):
    client, Session, headers, jid, sid = _endpoint_setup(monkeypatch)
    db = Session()
    db.add(models.PathStep(journey_id=jid, order=2, skill_id="git", skill_name="Git",
                           objective="old", milestone="m", status="completed"))
    db.commit()
    path = LearningPath(target_role="Backend Developer", steps=[_new("git"), _new("git")])
    with patch("app.agents.planner_agent.build_path", return_value=(path, [])), \
         patch("app.agents.verifier_agent.verify_plan", return_value=_outcome(path)), \
         patch("app.agents.competency_agent.explain_competencies", return_value={}):
        r = client.post(f"/api/tracker/journey/{jid}/recalculate", headers=headers)
    assert r.status_code == 502
    db = Session()
    assert db.get(models.PathStep, sid).objective == "old"
    assert db.query(models.PathStep).count() == 2
    assert db.query(models.CompetencyHistory).count() == 0


def _aside(skill_id):
    return SetAsideStep(skill_id=skill_id, skill_name=skill_id.title(), reason="no catalog course")


def test_apply_replan_keep_skill_ids_not_deleted_or_updated():
    db, user, j = _db()
    kept = _step(db, j, 1, "java", status="in_progress", quiz_score=55, time_spent_minutes=40)
    _quiz(db, kept, user)
    dup = _step(db, j, 3, "java")  # duplicate row of a kept skill is kept too
    _step(db, j, 2, "python")
    n = crud.apply_replan(db, j, [_new("python", "fresh"), _new("java", "ignored")],
                          keep_skill_ids=frozenset({"java"}))
    db.commit()
    assert n == 1
    db.refresh(kept)
    assert (kept.objective, kept.order, kept.quiz_score, kept.time_spent_minutes) == ("old", 1, 55, 40)
    assert db.get(models.PathStep, dup.id) is not None
    assert db.query(models.Quiz).filter(models.Quiz.step_id == kept.id).count() == 1
    assert db.query(models.PathStep).count() == 3


def test_set_aside_row_is_not_counted_in_merged_size():
    db, user, j = _db()
    _step(db, j, 1, "java")
    _step(db, j, 2, "python")
    assert crud.apply_replan(db, j, [_new("python")], keep_skill_ids=frozenset({"java"})) == 1


def test_set_aside_skill_keeps_its_tracker_row_untouched(monkeypatch):
    client, Session, headers, jid, sid = _endpoint_setup(monkeypatch)
    db = Session()
    aside = _step(db, db.get(models.LearningJourney, jid), 2, "java", status="in_progress",
                  quiz_score=55, time_spent_minutes=40)
    aside_id = aside.id
    path = LearningPath(target_role="Backend Developer", steps=[_new("python", "replanned")])
    with patch("app.agents.planner_agent.build_path", return_value=(path, [])), \
         patch("app.agents.verifier_agent.verify_plan",
               return_value=_outcome(path, set_aside=[_aside("java")])), \
         patch("app.agents.competency_agent.explain_competencies", return_value={}):
        r = client.post(f"/api/tracker/journey/{jid}/recalculate", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["regenerated_steps"] == 1 and r.json()["verified"] is True
    row = Session().get(models.PathStep, aside_id)
    assert row is not None and (row.quiz_score, row.time_spent_minutes, row.objective) == (55, 40, "old")
    assert row.status == "in_progress"


def test_all_set_aside_returns_502_and_changes_nothing(monkeypatch):
    client, Session, headers, jid, sid = _endpoint_setup(monkeypatch)
    empty = LearningPath(target_role="Backend Developer", steps=[])
    with patch("app.agents.planner_agent.build_path", return_value=(empty, [])), \
         patch("app.agents.verifier_agent.verify_plan",
               return_value=_outcome(empty, set_aside=[_aside("python")])), \
         patch("app.agents.competency_agent.explain_competencies", return_value={}):
        r = client.post(f"/api/tracker/journey/{jid}/recalculate", headers=headers)
    assert r.status_code == 502
    db = Session()
    row = db.get(models.PathStep, sid)
    assert (row.objective, row.status, row.quiz_score) == ("old", "struggling", 40)
    assert db.query(models.PathStep).count() == 1
    assert db.query(models.CompetencyHistory).count() == 0


def test_advisory_low_replans_once(monkeypatch):
    client, Session, headers, jid, sid = _endpoint_setup(monkeypatch)
    path = LearningPath(target_role="Backend Developer", steps=[_new("python", "replanned")])
    low = _outcome(path, score=1)
    low.critique.revision_request = "tighten objectives"
    assert low.advisory_low
    with patch("app.agents.planner_agent.build_path", return_value=(path, [])) as bp, \
         patch("app.agents.verifier_agent.verify_plan", side_effect=[low, _outcome(path)]) as vp, \
         patch("app.agents.competency_agent.explain_competencies", return_value={}):
        r = client.post(f"/api/tracker/journey/{jid}/recalculate", headers=headers)
    assert r.status_code == 200, r.text
    assert bp.call_count == 2 and vp.call_count == 2
    first, second = (c.kwargs["revision_request"] for c in bp.call_args_list)
    assert "tighten objectives" not in first
    assert second.endswith("tighten objectives") and second.startswith(first)
    assert r.json()["verified"] is True
