"""Controlled latency benchmark of the full advisory pipeline (LangGraph: profile, review, market, gap, plan, verify).

Two configurations on the same learner and role:
  groq   Groq first (openai/gpt-oss-120b, key rotation), Ollama only as the fallback  (production default)
  local  Groq disabled, local Ollama qwen2.5:7b-instruct only
The first local run is a COLD run (model unloaded from GPU memory beforehand); the others are warm.
A Groq run is flagged if any call had to fall back to Ollama (then it is not a clean Groq measurement).

    .venv\\Scripts\\python.exe -m eval.bench_latency --config groq --n 10
    .venv\\Scripts\\python.exe -m eval.bench_latency --config local --n 10
Add --live to fetch real postings with JobSpy instead of replaying the frozen snapshot.
"""
import argparse
import json
import subprocess
import time

ap = argparse.ArgumentParser()
ap.add_argument("--config", required=True, choices=["groq", "local"])
ap.add_argument("--n", type=int, default=10)
ap.add_argument("--live", action="store_true")
ap.add_argument("--role", default="Data Scientist")
ap.add_argument("--profile", default="data_intermediate")
args = ap.parse_args()

from .common import RESULTS, append_jsonl, configure, environment, install_replay  # noqa: E402

configure(args.config)
if not args.live:
    install_replay()
from app.core.vectorstore import warm_up  # noqa: E402

warm_up()
from . import conditions as C  # noqa: E402
import app.core.graph as graph  # noqa: E402
from app.schemas import AdviseRequest  # noqa: E402

from .profiles import PROFILES  # noqa: E402

C.instrument()
NODE_TIMES: dict = {}


def timed(name, fn):
    def wrapper(state):
        t0 = time.perf_counter()
        try:
            return fn(state)
        finally:
            NODE_TIMES[name] = round(NODE_TIMES.get(name, 0.0) + time.perf_counter() - t0, 3)
    return wrapper


for node in ("profile", "review", "market", "gap", "plan", "verify"):
    setattr(graph, f"{node}_node", timed(node, getattr(graph, f"{node}_node")))
graph.build_graph.cache_clear()

spec = PROFILES[args.profile]
req = AdviseRequest(resume_text=spec["resume"], target_role=args.role,
                    hours_per_week=spec["hours_per_week"], education=spec["education"])
tag = f"{args.config}{'_live' if args.live else ''}"
out = RESULTS / f"latency_{tag}.jsonl"
(RESULTS / f"environment_latency_{tag}.json").write_text(json.dumps(environment(), indent=1), encoding="utf-8")


def unload_local_model():
    subprocess.run(["ollama", "stop", "qwen2.5:7b-instruct"], capture_output=True, timeout=60)
    time.sleep(5)


for i in range(1, args.n + 1):
    cold = args.config == "local" and i == 1
    if cold:
        unload_local_model()
    NODE_TIMES.clear()
    C.drain_calls()
    t0 = time.perf_counter()
    err = None
    result = None
    try:
        result = graph.run_advisor(req)
    except Exception as e:
        err = f"{type(e).__name__}: {e}"
    total = round(time.perf_counter() - t0, 2)
    calls = C.summarise_calls(C.drain_calls())
    fell_back = args.config == "groq" and calls["calls_by_backend"]["ollama"] > 0
    rec = {"config": args.config, "live_postings": args.live, "run": i, "cold": cold, "seconds": total,
           "node_seconds": dict(NODE_TIMES), **calls, "groq_fell_back_to_ollama": fell_back, "error": err,
           "revisions_used": getattr(result, "revisions_used", None),
           "fgcr_mean": round(result.critique.mean_score, 3) if result and result.critique else None,
           "passed": result.critique.passed if result and result.critique else None,
           "n_steps": len(result.path.steps) if result and result.path else None}
    append_jsonl(out, rec)
    print(f"[{args.config}] run {i}/{args.n}{' (cold)' if cold else ''}: {total}s  "
          f"calls={calls['llm_calls']} backends={calls['calls_by_backend']} nodes={NODE_TIMES}"
          f"{'  FALLBACK' if fell_back else ''}{'  ERROR ' + err if err else ''}", flush=True)
