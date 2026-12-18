"""eval.conditions: raw vs delivered plans in the loop, and the "no rules" ablation."""
import json

import app.agents.verifier_agent as verifier
import app.core.graph as graph
from app.agents.verifier_agent import VerifyOutcome
from app.schemas import FGCRCritique, GapReport, LearningPath, PathStep, SetAsideStep, StudentProfile
from eval import conditions as C

RAW = LearningPath(target_role="R", steps=[
    PathStep(order=1, skill_id="sql", skill_name="SQL", objective="raw"),
    PathStep(order=2, skill_id="git", skill_name="Git", objective="raw")])
DELIVERED = LearningPath(target_role="R", steps=[PathStep(order=1, skill_id="sql", skill_name="SQL", objective="fixed")])
PROFILE = StudentProfile(hours_per_week=10, target_role="R")
GAPS = GapReport(target_role="R")


def _outcome():
    c = FGCRCritique(feasibility=4.5, groundedness=4.5, coverage=4.5, realism=4.5, passed=True)
    return VerifyOutcome(DELIVERED, c, [], ["dropped git"], [SetAsideStep(skill_id="git", skill_name="Git", reason="r")])


def test_loop_returns_delivered_path_and_the_raw_plan(monkeypatch):
    monkeypatch.setattr(graph, "build_path", lambda *a, **k: (RAW, []))
    monkeypatch.setattr(graph, "verify_plan", lambda *a: _outcome())
    final, attempts, raw = C._run_loop(PROFILE, GAPS, verify=True)
    path, critique, revisions = final["path"], final.get("critique"), final.get("revisions", 0)
    assert path == DELIVERED and raw == RAW and path != raw
    assert critique.passed and revisions == 0 and attempts == [{"mean": 4.5, "passed": True}]


def test_loop_without_verify_delivers_the_raw_plan(monkeypatch):
    monkeypatch.setattr(graph, "build_path", lambda *a, **k: (RAW, []))
    final, attempts, raw = C._run_loop(PROFILE, GAPS, verify=False)
    path = final["path"]
    assert path == raw == RAW and attempts == []


def test_run_system_row_is_json_and_keeps_both_plans(monkeypatch):
    monkeypatch.setattr(graph, "build_path", lambda *a, **k: (RAW, []))
    monkeypatch.setattr(graph, "verify_plan", lambda *a: _outcome())
    row = C.run_system("full", PROFILE, GAPS)
    row = json.loads(json.dumps(row))
    assert LearningPath(**row["raw_path"]) == RAW and LearningPath(**row["path"]) == DELIVERED
    assert row["repairs"] == ["dropped git"] and row["set_aside"][0]["skill_id"] == "git"


def test_evaluate_scores_a_verifying_condition_with_its_set_aside_ids(monkeypatch):
    seen = {}
    monkeypatch.setattr(C, "get_profile", lambda *a: (PROFILE, []))
    monkeypatch.setattr(C, "market_and_gaps", lambda *a: (type("D", (), {"postings_analysed": 0})(), GAPS))
    monkeypatch.setattr(C, "run_system", lambda *a: {"plan": {"steps": [], "total_weeks": 0},
                                                     "set_aside": [{"skill_id": "git"}]})
    monkeypatch.setattr(C, "score_plan", lambda plan, g, p, **kw: seen.update(kw) or {})
    C.evaluate("full", "R", "k", {})
    assert seen == {"set_aside_ids": frozenset({"git"})}
    monkeypatch.setattr(C, "run_system", lambda *a: {"plan": {"steps": [], "total_weeks": 0}})
    seen.clear()
    C.evaluate("no_verifier", "R", "k", {})
    assert seen == {"set_aside_ids": frozenset()}


def test_no_rule_caps_means_no_rules_and_restores_both_functions():
    real_check, real_enforce = verifier.check_plan, verifier.enforce_rules
    with C.no_rule_caps():
        assert verifier.check_plan(RAW, GAPS, PROFILE) == []
        out = verifier.enforce_rules(RAW, GAPS, PROFILE)
        assert out.path is RAW and out.repairs == [] and out.set_aside == [] and out.issues_before == []
    assert verifier.check_plan is real_check and verifier.enforce_rules is real_enforce


def test_no_rule_caps_restores_on_exception():
    real_check, real_enforce = verifier.check_plan, verifier.enforce_rules
    try:
        with C.no_rule_caps():
            raise RuntimeError
    except RuntimeError:
        pass
    assert verifier.check_plan is real_check and verifier.enforce_rules is real_enforce
