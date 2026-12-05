"""Latency benchmark of the full advisory pipeline (LangGraph: profile, review, market, gap, plan, verify) on local Ollama.

Per-node time comes from the events of graph.stream_advisor. The first run is a COLD run (model unloaded from
memory beforehand); the others are warm.

    .venv/Scripts/python -m eval.bench_latency --runs 10
Add --live to fetch real postings with JobSpy instead of replaying the frozen snapshot.
"""
import argparse
import json
import subprocess
import time


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", "--n", dest="runs", type=int, default=10)
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--role", default="Data Scientist")
    ap.add_argument("--profile", default="data_intermediate")
    args = ap.parse_args(argv)

    from .common import RESULTS, append_jsonl, configure, environment, install_replay

    configure("jobspy" if args.live else "snapshot")
    if not args.live:
        install_replay()
    from app.config import get_settings
    from app.core.graph import stream_advisor
    from app.core.vectorstore import warm_up
    from app.schemas import AdviseRequest

    from . import conditions as C
    from .profiles import PROFILES

    warm_up()
    C.instrument()
    model = get_settings().ollama_model
    spec = PROFILES[args.profile]
    req = AdviseRequest(resume_text=spec["resume"], target_role=args.role,
                        hours_per_week=spec["hours_per_week"], education=spec["education"])
    tag = f"local{'_live' if args.live else ''}"
    out = RESULTS / f"latency_{tag}.jsonl"
    (RESULTS / f"environment_latency_{tag}.json").write_text(json.dumps(environment(), indent=1), encoding="utf-8")

    for i in range(1, args.runs + 1):
        cold = i == 1
        if cold:
            subprocess.run(["ollama", "stop", model], capture_output=True, timeout=60)
            time.sleep(5)
        node_times: dict = {}
        last = [time.perf_counter()]

        def on_event(stage, msg):
            if msg != "done":
                return
            now = time.perf_counter()
            node_times[stage] = round(node_times.get(stage, 0.0) + now - last[0], 3)
            last[0] = now

        C.drain_calls()
        t0 = time.perf_counter()
        err = result = None
        try:
            result = stream_advisor(req, on_event)
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
        total = round(time.perf_counter() - t0, 2)
        calls = C.summarise_calls(C.drain_calls())
        rec = {"config": "local", "model": model, "live_postings": args.live, "run": i, "cold": cold,
               "seconds": total, "node_seconds": node_times, **calls, "error": err,
               "revisions_used": getattr(result, "revisions_used", None),
               "fgcr_mean": round(result.critique.mean_score, 3) if result and result.critique else None,
               "passed": result.critique.passed if result and result.critique else None,
               "n_steps": len(result.path.steps) if result and result.path else None}
        append_jsonl(out, rec)
        print(f"[local] run {i}/{args.runs}{' (cold)' if cold else ''}: {total}s  calls={calls['llm_calls']} "
              f"nodes={node_times}{'  ERROR ' + err if err else ''}", flush=True)


if __name__ == "__main__":
    main()
