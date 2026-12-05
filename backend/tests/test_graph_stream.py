"""graph.stream_advisor: node + custom progress events, and the notes reducer."""
import pytest

from app.core import graph
from app.schemas import (AdviseRequest, FGCRCritique, GapReport, LearningPath, MarketDemandProfile,
                         PathStep, ResumeReviewResult, StudentProfile, StudentSkill)

ROLE = "Backend Developer"


def _critique(passed: bool) -> FGCRCritique:
    return FGCRCritique(feasibility=4, groundedness=4, coverage=4, realism=4, passed=passed,
                        revision_request="" if passed else "add sql")


@pytest.fixture
def patched(monkeypatch):
    verdicts = iter([False, True])  # one revision, then pass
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
    monkeypatch.setattr(graph, "build_path", lambda *a, **k: (LearningPath(target_role=ROLE, steps=[
        PathStep(order=i, skill_id="sql", skill_name="SQL", objective="o") for i in (1, 2, 3)]),
        [next(plans)]))
    monkeypatch.setattr(graph, "verify_path", lambda *a: (_critique(next(verdicts)), [next(verifies)]))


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
        ("verify", "revision 1 requested"), ("verify", "done"),
        ("plan", "3 steps drafted"), ("plan", "done"),
        ("verify", "passed"), ("verify", "done"),
    ]
    assert result.revisions_used == 1 and result.critique.passed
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
