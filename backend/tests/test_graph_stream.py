"""graph.stream_advisor: node + custom progress events, and the notes reducer."""
import pytest

from app.agents.verifier_agent import VerifyOutcome
from app.core import graph
from app.schemas import (AdviseRequest, FGCRCritique, GapReport, LearningPath, MarketDemandProfile,
                         PathStep, ResumeReviewResult, SetAsideStep, StudentProfile, StudentSkill)

ROLE = "Backend Developer"


def _path(n: int = 3) -> LearningPath:
    return LearningPath(target_role=ROLE, steps=[
        PathStep(order=i, skill_id="sql", skill_name="SQL", objective="o") for i in range(1, n + 1)])


def _outcome(low: bool, repairs=(), set_aside=(), path=None, notes=()) -> VerifyOutcome:
    s = 1.0 if low else 4.5  # mean vs verifier_pass_threshold (3.5)
    critique = FGCRCritique(feasibility=s, groundedness=s, coverage=s, realism=s, passed=True,
                            revision_request="add sql" if low else "")
    return VerifyOutcome(path or _path(), critique, list(notes), list(repairs), list(set_aside))


@pytest.fixture
def patched(monkeypatch):
    verdicts = iter([True, False])  # advisory low once, then fine
    plans = iter(["plan-1", "plan-2"])
    verifies = iter(["verify-1", "verify-2"])
    monkeypatch.setattr(graph, "build_profile", lambda *a: (StudentProfile(skills=[
        StudentSkill(skill_id="python", name="Python"),
        StudentSkill(skill_id="git", name="Git")]), ["profile-note"]))
    monkeypatch.setattr(graph, "review_resume", lambda *a: (ResumeReviewResult(), ["review-note"]))
    monkeypatch.setattr(graph, "analyse_market", lambda role: (
        MarketDemandProfile(target_role=role, postings_analysed=50, source="snapshot",
                            as_of="2026-10-08"), {}, ["market-note"]))
    monkeypatch.setattr(graph, "compute_gaps", lambda *a: GapReport(target_role=ROLE))
    monkeypatch.setattr(graph, "build_path", lambda *a, **k: (_path(), [next(plans)]))
    monkeypatch.setattr(graph, "verify_plan",
                        lambda *a: _outcome(next(verdicts), notes=[next(verifies)]))


REQ = AdviseRequest(resume_text="python and git", target_role=ROLE)


def test_stream_advisor_emits_node_and_custom_events(patched):
    events = []
    result = graph.stream_advisor(REQ, lambda stage, msg: events.append((stage, msg)))
    assert events == [
        ("profile", "2 skills found"), ("profile", "done"),
        ("review", "done"),
        ("market", "50 postings from snapshot as of 2026-10-08"), ("market", "done"),
        ("gap", "done"),
        ("plan", "3 steps drafted"), ("plan", "done"),
        ("verify", "revision requested"), ("verify", "done"),
        ("plan", "3 steps drafted"), ("plan", "done"),
        ("verify", "passed"), ("verify", "done"),
    ]
    assert result.revisions_used == 1
    assert len(result.path.steps) == 3 and result.demand.postings_analysed == 50


def test_notes_accumulate_without_duplicates(patched):
    result = graph.run_advisor(REQ)
    assert result.notes == ["profile-note", "review-note", "market-note",
                            "plan-1", "verify-1", "plan-2", "verify-2"]


def test_market_message_without_as_of(patched, monkeypatch):
    monkeypatch.setattr(graph, "analyse_market", lambda role: (
        MarketDemandProfile(target_role=role, postings_analysed=7, source="jobspy"), {}, []))
    events = []
    graph.stream_advisor(REQ, lambda stage, msg: events.append((stage, msg)))
    assert ("market", "7 postings from jobspy (live)") in events


def test_verify_message_reports_repaired_and_set_aside(patched, monkeypatch):
    monkeypatch.setattr(graph, "verify_plan", lambda *a: _outcome(
        False, repairs=["r1", "r2"], set_aside=[SetAsideStep(skill_id="x", skill_name="X", reason="why")]))
    events = []
    graph.stream_advisor(REQ, lambda stage, msg: events.append((stage, msg)))
    assert ("verify", "2 repaired, 1 set aside") in events


def test_one_advisory_replan_then_deliver(patched):
    result = graph.run_advisor(REQ)
    assert result.revisions_used == 1
    assert not result.critique.mean_score < 3.5  # the delivered critique is the second, fine one


def test_replan_budget_is_one(patched, monkeypatch):
    calls = []
    monkeypatch.setattr(graph, "verify_plan", lambda *a: calls.append(1) or _outcome(True))
    result = graph.run_advisor(REQ)
    assert len(calls) == 2 and result.revisions_used == 1  # one re-plan, then delivered as is
    assert result.path is not None


def test_repairs_and_set_aside_reach_the_result(patched, monkeypatch):
    aside = SetAsideStep(skill_id="docker", skill_name="Docker", reason="no resource", roadmap_url="u")
    delivered = _path(2)
    monkeypatch.setattr(graph, "verify_plan", lambda *a: _outcome(
        False, repairs=["capped SQL"], set_aside=[aside], path=delivered))
    result = graph.run_advisor(REQ)
    assert result.repairs == ["capped SQL"] and result.set_aside == [aside]
    assert result.path == delivered  # the repaired path is delivered, not the drafted one


def test_no_did_not_pass_note_is_emitted(patched, monkeypatch):
    monkeypatch.setattr(graph, "verify_plan", lambda *a: _outcome(True))
    result = graph.run_advisor(REQ)
    assert not any("did not fully pass" in n for n in result.notes)


def test_every_step_set_aside_still_returns_a_result(patched, monkeypatch):
    aside = [SetAsideStep(skill_id=i, skill_name=i.upper(), reason="r") for i in ("a", "b")]
    monkeypatch.setattr(graph, "verify_plan", lambda *a: _outcome(
        False, set_aside=aside, path=_path(0)))
    result = graph.run_advisor(REQ)
    assert result.path.steps == [] and result.set_aside == aside
