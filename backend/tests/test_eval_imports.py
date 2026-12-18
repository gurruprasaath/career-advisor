import importlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("mod", ["eval.common", "eval.conditions", "eval.bench_latency",
                                 "eval.gap_stability", "eval.run_matrix", "eval.threshold_study",
                                 "eval.fault_injection", "eval.fault_study", "eval.metrics",
                                 "scripts.find_missing_skills"])
def test_imports(mod):
    importlib.import_module(mod)


def test_no_groq_or_legacy_names_left():
    src = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "app").rglob("*.py"))
    for name in ("groq", "GROQ", "invoke_llm", "get_llm", "extract_json", "planner_model", "fast_model"):
        assert name not in src


def test_configure_defaults_to_snapshot_and_has_no_groq(monkeypatch):
    import os
    from eval.common import configure
    monkeypatch.delenv("JOB_PROVIDER", raising=False)
    configure()
    assert os.environ["JOB_PROVIDER"] == "snapshot"
    assert "llm" not in configure.__code__.co_varnames[:configure.__code__.co_argcount]


def test_instrument_counts_chat_json_calls_per_agent(monkeypatch):
    import app.agents.planner_agent as planner
    import app.core.llm as llm
    from pydantic import BaseModel
    from eval import conditions as C

    class Out(BaseModel):
        x: int

    monkeypatch.setattr(llm, "_chat", lambda *a, **k: '{"x": 1}')
    monkeypatch.setattr(planner, "chat_json", planner.chat_json)  # restored after the test
    C.instrument()
    C.drain_calls()
    assert planner.chat_json("p", Out) == Out(x=1)
    assert [c["agent"] for c in C.drain_calls()] == ["planner"]


def test_instrument_times_judge_calls_as_judge(monkeypatch):
    import app.agents.verifier_agent as verifier
    import app.core.llm as llm
    from pydantic import BaseModel
    from eval import conditions as C
    from eval.common import JUDGE_MODEL

    class Out(BaseModel):
        x: int

    monkeypatch.setattr(llm, "_chat", lambda *a, **k: '{"x": 1}')
    monkeypatch.setattr(verifier, "chat_json", verifier.chat_json)  # restored after the test
    C.instrument()
    C.drain_calls()
    verifier.chat_json("p", Out)
    verifier.chat_json("p", Out, model=JUDGE_MODEL)
    assert [c["agent"] for c in C.drain_calls()] == ["verifier", "judge"]


def test_v2_result_paths_do_not_point_at_v1_files():
    from eval.common import MATRIX_ENV, MATRIX_JSONL, latency_paths, profile_path
    paths = [MATRIX_JSONL, MATRIX_ENV, *latency_paths(False), *latency_paths(True), profile_path("p1")]
    assert all("v2" in p.name for p in paths)
    assert not {p.name for p in paths} & {"matrix_local.jsonl", "latency_local.jsonl", "environment_local.json",
                                          "profile_p1.json"}


def test_eval_scripts_read_v2_profiles_only():
    src = "\n".join((ROOT / "eval" / f"{m}.py").read_text(encoding="utf-8")
                    for m in ("conditions", "fault_injection", "gap_stability", "threshold_study"))
    assert 'f"profile_{' not in src
