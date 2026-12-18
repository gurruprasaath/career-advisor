from unittest.mock import MagicMock, patch

import pytest

from app.agents.verifier_agent import RuleOutcome
from app.core.plan_rules import RuleIssue, formula_weeks
from app.core.taxonomy import subtopics_for
from app.llm_schemas import Critique
from app.schemas import GapReport, LearningPath, PathResource, PathStep, SkillGap, StudentProfile
from eval import fault_study as fs
from eval.fault_injection import FAULT_KINDS, inject

NAMES = {"javascript": "JavaScript", "react": "React", "python": "Python", "sql": "SQL"}
CATALOG = {"c-js": "javascript", "c-js2": "javascript", "c-re": "react", "c-re2": "react", "c-py": "python",
           "c-py2": "python", "c-sql": "sql", "c-sql2": "sql"}
PLAN = [("javascript", 4), ("react", 4), ("python", 4), ("sql", 6)]


def _issue(kind, sid):
    return RuleIssue(kind, "F", sid, "m")


def _res(cid):
    return PathResource(course_id=cid, title=f"Course {cid}", provider="p", url=f"http://x/{cid}")


def _clean(hours=10):
    steps = [PathStep(order=i + 1, skill_id=sid, skill_name=NAMES[sid], objective="o",
                      estimated_weeks=formula_weeks(n, hours), resources=[_res(next(c for c, s in CATALOG.items() if s == sid))],
                      subtopics=subtopics_for(sid)[:n]) for i, (sid, n) in enumerate(PLAN)]
    path = LearningPath(target_role="R", steps=steps, total_weeks=round(sum(s.estimated_weeks for s in steps), 1))
    gaps = GapReport(target_role="R", gaps=[
        SkillGap(skill_id=s, name=NAMES[s], demand_share=0.5, current_level="none", required_level="intermediate",
                 gap_size=0.5, priority=p) for s, p in (("react", 0.5), ("sql", 0.4))])
    return path, gaps, StudentProfile(hours_per_week=hours, target_role="R")


@pytest.fixture
def env():
    """A fake catalog for the rules, the repair and the independent checker; nothing reaches Chroma or a model."""
    coll = MagicMock()
    coll.get.return_value = {"ids": list(CATALOG), "metadatas": [{"skill_id": s} for s in CATALOG.values()]}
    cat = {"ids": set(CATALOG), "urls": {f"http://x/{c}" for c in CATALOG}, "skill_by_id": dict(CATALOG),
           "skill_by_url": {f"http://x/{c}": s for c, s in CATALOG.items()}}

    def curate(items, k=2):
        return {it["skill_id"]: [_res(c) for c, s in CATALOG.items() if s == it["skill_id"]][:k] for it in items}

    with patch("app.core.plan_rules.courses_collection", return_value=coll), \
         patch("app.core.plan_repair.courses_collection", return_value=coll), \
         patch("app.core.catalog.dead_ids", return_value=set()), \
         patch("app.core.plan_repair.curate_resources_batch", side_effect=curate), \
         patch("app.agents.planner_agent.curate_resources_batch", side_effect=curate), \
         patch("eval.metrics.catalog", return_value=cat), \
         patch("app.core.llm._chat", side_effect=AssertionError("model called")):
        yield


def _cases():
    path, gaps, prof = _clean()
    out = [fs.Case("r__p", "Data Scientist", "clean", None, path, frozenset(), gaps, prof)]
    for kind in FAULT_KINDS:
        inj = inject(kind, path, gaps, prof)
        out.append(fs.Case("r__p", "Data Scientist", kind, inj.skill_id, inj.path, inj.dead_ids, gaps, prof))
    return out


# ---- pure functions -------------------------------------------------------------------------
def test_is_caught_needs_a_new_issue_of_the_right_kind_and_skill():
    assert fs.is_caught([], [_issue("prereq_order", "react")], "prereq", "react")
    assert not fs.is_caught([_issue("prereq_order", "react")], [_issue("prereq_order", "react")], "prereq", "react")
    assert not fs.is_caught([], [_issue("weekly_load", "react")], "prereq", "react")
    assert not fs.is_caught([], [_issue("prereq_order", "sql")], "prereq", "react")


def test_recall_per_kind_skips_clean_and_error_rows():
    rows = [{"plan_id": "a", "fault": "prereq", "verifier": "rules", "caught": True},
            {"plan_id": "b", "fault": "prereq", "verifier": "rules", "caught": False},
            {"plan_id": "a", "fault": "dead_link", "verifier": "rules", "caught": True},
            {"plan_id": "a", "fault": "clean", "verifier": "rules", "caught": True},
            {"plan_id": "c", "fault": "prereq", "verifier": "rules", "caught": None, "error": "down"},
            {"plan_id": "a", "fault": "prereq", "verifier": "judge", "caught": False}]
    assert fs.recall(rows, "rules") == {"prereq": 0.5, "dead_link": 1.0}
    assert fs.recall(rows, "judge") == {"prereq": 0.0}


def test_false_alarm_rate_counts_unlabelled_separately():
    flags = [{"key": "a|weekly_load|sql"}, {"key": "b|level_jump|react"}, {"key": "c|dead_link|python"}]
    labels = {"a|weekly_load|sql": "real", "b|level_jump|react": "false_alarm"}
    got = fs.false_alarm_rate(flags, labels)
    assert got == {"flags": 3, "labelled": 2, "real": 1, "false_alarm": 1, "unlabelled": 1, "rate": 0.5}
    assert fs.false_alarm_rate(flags, {})["rate"] is None


def test_false_pass_counts_flagged_steps_uncovered_gaps_and_total_weeks():
    ok = {"flagged_skills": [], "uncovered_gap_skills": [], "total_week_violation": False}
    assert not fs.false_pass(ok)
    assert fs.false_pass({**ok, "flagged_skills": ["sql"]})
    assert fs.false_pass({**ok, "uncovered_gap_skills": ["react"]})
    assert fs.false_pass({**ok, "total_week_violation": True})


def test_pending_skips_completed_keys_for_that_verifier_only(env):
    cases = _cases()[:3]
    done = {(cases[0].plan_id, cases[0].fault, "llm_only")}
    assert fs.pending(cases, done, "llm_only") == cases[1:]
    assert fs.pending(cases, done, "judge") == cases


def _rules_row(pid, fault, outcome=None, fp=False, issues=(), role="Data Scientist", ms=2.0):
    return {"plan_id": pid, "role": role, "fault": fault, "verifier": "rules", "skill_id": "sql",
            "caught": fault != "clean" or bool(issues), "issues": [list(i) for i in issues], "outcome": outcome,
            "repair_ms": ms, "false_pass": fp, "no_verifier_false_pass": fault != "clean",
            "n_steps_raw": 4, "n_steps_delivered": 4 if outcome != "set_aside" else 3,
            "n_set_aside": int(outcome == "set_aside"), "coverage_after_set_aside": 1.0,
            **({} if fault == "clean" else {"checker_sees_fault": fault != "weekly_load"})}


def test_summarise_on_a_tiny_input():
    rules = [_rules_row("p1", "clean", issues=[("weekly_load", "sql")], role="Data Engineer"),
             _rules_row("p2", "clean"),
             _rules_row("p1", "prereq", "repaired"), _rules_row("p1", "weekly_load", "set_aside", ms=4.0)]
    llm = [{"plan_id": "p1", "fault": "prereq", "verifier": "llm_only", "caught": False, "mean": 4.0, "seconds": 1.0},
           {"plan_id": "p1", "fault": "prereq", "verifier": "judge", "caught": None, "error": "down", "seconds": 0},
           {"plan_id": "p1", "fault": "prereq", "verifier": "judge", "caught": True, "mean": 2.0, "seconds": 6.0},
           {"plan_id": "p1", "fault": "weekly_load", "verifier": "judge", "caught": False, "mean": 4.0, "seconds": 8.0}]
    s = fs.summarise(rules, llm, {"p1|weekly_load|sql": "false_alarm"})
    assert s["false_pass"] == {"numerator": 0, "denominator": 4, "rate": 0.0}
    assert s["false_pass_no_verifier"]["numerator"] == 2
    assert s["outcomes"]["prereq"] == {"repaired": 1, "set_aside": 0, "not_handled": 0}
    assert s["outcomes"]["weekly_load"] == {"repaired": 0, "set_aside": 1, "not_handled": 0}
    assert s["recall"]["rules"] == {"prereq": 1.0, "weekly_load": 1.0}
    assert s["recall"]["llm_only"] == {"prereq": 0.0}
    assert s["recall"]["judge"] == {"prereq": 1.0, "weekly_load": 0.0}  # the later retry replaced the error row
    assert s["recall"]["rules_or_judge"] == {"prereq": 1.0, "weekly_load": 1.0}
    assert s["errors"]["judge"] == 0
    assert s["natural"]["fault_rate"] == 0.5 and s["natural"]["flags_by_kind"] == {"weekly_load": 1}
    assert s["false_alarm"]["all"]["rate"] == 1.0 and s["false_alarm"]["held_out"]["flags"] == 0
    assert s["latency"]["repair_ms_mean"] == 2.5 and s["latency"]["judge_s_mean"] == 7.0
    assert s["cases"]["faulty"] == {k: (1 if k in ("prereq", "weekly_load") else 0) for k in FAULT_KINDS}
    assert s["plan_size"] == {"n_steps_raw": 4.0, "n_steps_delivered": 3.75, "n_set_aside": 0.25,
                              "coverage_after_set_aside": 1.0}
    assert s["checker_sees_fault"] == {**{k: None for k in FAULT_KINDS}, "prereq": 1.0, "weekly_load": 0.0}
    md = fs.to_markdown(s)
    assert "0 / 4" in md and "rules_or_judge" in md
    assert "3.75" in md and "0.25" in md and "checker sees fault" in md
    assert "'off_catalog': 0" in md


# ---- the stages, hermetic --------------------------------------------------------------------
@pytest.mark.parametrize("fault", ("clean",) + FAULT_KINDS)
def test_rules_stage_catches_each_fault_and_delivers_no_false_pass(env, fault):
    cases = _cases()
    rows = {r["fault"]: r for r in fs.rules_stage(cases)}
    row = rows[fault]
    assert row["false_pass"] is False
    if fault == "clean":
        assert row["issues"] == [] and row["no_verifier_false_pass"] is False
    else:
        assert row["caught"] is True
        assert row["outcome"] in ("repaired", "set_aside")
        assert row["no_verifier_false_pass"] is True  # the independent checker sees the fault (dead links too)
        assert row["checker_sees_fault"] is True
    assert row["n_steps_raw"] == len(next(c for c in cases if c.fault == fault).path.steps)
    assert row["n_steps_delivered"] + row["n_set_aside"] >= 1
    assert row["coverage_after_set_aside"] == 1.0


def test_false_pass_can_be_nonzero_when_the_rules_do_nothing(env):
    with patch("eval.fault_study.enforce_rules", lambda p, g, pr: RuleOutcome(p, [], [], [])):
        rows = fs.rules_stage(_cases())
    faulty = [r for r in rows if r["fault"] != "clean"]
    assert len(faulty) == len(FAULT_KINDS) and all(r["false_pass"] is True for r in faulty)
    assert fs.summarise(rows, [], {})["false_pass"]["numerator"] > 0


def test_weekly_load_repaired_under_the_level_jump_label_counts_as_repaired(env):
    path, gaps, prof = _clean()
    bad = path.model_copy(deep=True)
    subs = subtopics_for("python")
    step = next(s for s in bad.steps if s.skill_id == "python")
    step.subtopics, step.estimated_weeks = [subs[0], subs[1], subs[-1]], 1.0  # overloaded and a level jump
    cases = [fs.Case("r__p", "R", "clean", None, path, frozenset(), gaps, prof),
             fs.Case("r__p", "R", "weekly_load", "python", bad, frozenset(), gaps, prof)]
    row = fs.rules_stage(cases)[1]
    assert {"weekly_load", "level_jump"} <= {k for k, sid in row["issues"] if sid == "python"}
    assert row["outcome"] == "repaired" and row["false_pass"] is False


def _matrix_row(role, profile, path, top5, **kw):
    return {"condition": "full", "role": role, "profile": profile, "raw_path": path.model_dump(),
            "gap_summary": {"top5": top5}, **kw}


def test_build_cases_keeps_the_last_row_per_pair_and_reports_a_gap_mismatch(env, monkeypatch):
    path, gaps, prof = _clean()
    shorter = path.model_copy(update={"steps": path.steps[:3]})
    monkeypatch.setattr("eval.profiles.PROFILES", {"p": {}, "q": {}})
    monkeypatch.setattr(fs.C, "get_profile", lambda key, spec, role: (prof, []))
    monkeypatch.setattr(fs.C, "market_and_gaps", lambda profile, role: (None, gaps))
    top5 = [g.skill_id for g in gaps.gaps[:5]]
    rows = [_matrix_row("Data Scientist", "p", shorter, top5),
            _matrix_row("Data Scientist", "p", path, top5),
            _matrix_row("Data Scientist", "p", shorter, top5, error="boom"),  # a failed retry is not used
            _matrix_row("Data Scientist", "q", path, ["sql", "react"])]
    cases, errors = fs.build_cases(rows)
    clean = [c for c in cases if c.fault == "clean"]
    assert [c.plan_id for c in clean] == ["data-scientist__p"] and clean[0].path == path
    assert {c.plan_id for c in cases} == {"data-scientist__p"}
    assert [e["plan_id"] for e in errors] == ["data-scientist__q"] and "gap" in errors[0]["error"]


def test_natural_flags_list_clean_plan_issues_with_keys():
    rows = [_rules_row("p1", "clean", issues=[("weekly_load", "sql"), ("total_weeks", None)]),
            _rules_row("p1", "prereq", issues=[("prereq_order", "sql")])]
    assert [f["key"] for f in fs.natural_flags(rows)] == ["p1|weekly_load|sql", "p1|total_weeks|None"]


def test_llm_verdict_records_low_mean_as_caught_and_failures_as_errors(env):
    case = _cases()[1]
    low = Critique(feasibility=2, groundedness=3, coverage=3, realism=4, issues=[], revision_request="")
    with patch("eval.fault_study.advisory_critique", return_value=(low, [])) as ac:
        row = fs.llm_verdict(case, "judge")
    assert ac.call_args.kwargs == {"full_view": True, "model": fs.JUDGE_MODEL}
    assert row["caught"] is True and row["mean"] == 3.0 and "error" not in row
    with patch("eval.fault_study.advisory_critique", return_value=(None, ["Ollama down"])) as ac:
        row = fs.llm_verdict(case, "llm_only")
    assert ac.call_args.kwargs == {"full_view": False, "model": None}
    assert row["caught"] is None and row["error"] == "Ollama down"


def test_judge_refuses_while_a_qwen_case_has_only_an_error_row(env, tmp_path):
    cases = _cases()[:1]
    fs.append_jsonl(tmp_path / "verdicts_qwen.jsonl", {"plan_id": cases[0].plan_id, "fault": "clean",
                                                       "verifier": "llm_only", "caught": None, "error": "down"})
    with patch("eval.fault_study.llm_verdict", side_effect=AssertionError("judge ran")), pytest.raises(SystemExit):
        fs.run_llm_stage("judge", cases, tmp_path)


def test_llm_stage_resumes_retries_errors_and_judge_waits_for_qwen(env, tmp_path):
    cases = _cases()[:2]
    with pytest.raises(SystemExit):
        fs.run_llm_stage("judge", cases, tmp_path)
    calls = []

    def fake(case, verifier):
        calls.append((case.fault, verifier))
        bad = len(calls) == 1
        return {"plan_id": case.plan_id, "fault": case.fault, "verifier": verifier,
                "caught": None if bad else False, **({"error": "x"} if bad else {})}

    with patch("eval.fault_study.llm_verdict", side_effect=fake):
        fs.run_llm_stage("qwen", cases, tmp_path)
        fs.run_llm_stage("qwen", cases, tmp_path)  # only the errored case is retried
        assert calls == [("clean", "llm_only"), (cases[1].fault, "llm_only"), ("clean", "llm_only")]
        fs.run_llm_stage("judge", cases, tmp_path)
    assert calls[-2:] == [("clean", "judge"), (cases[1].fault, "judge")]
