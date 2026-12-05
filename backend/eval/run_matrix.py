"""Run the evaluation matrix: conditions x (role, learner profile) pairs.

    .venv/Scripts/python -m eval.run_matrix --conditions full --pairs all
Results are appended to eval/results/matrix_local.jsonl and the run can be resumed.
"""
import argparse
import json
import time
import traceback


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--conditions", default="full")
    ap.add_argument("--pairs", default="all", choices=["all", "ablation", "one"])
    ap.add_argument("--limit", type=int, default=0, help="stop after N new records (smoke test)")
    args = ap.parse_args(argv)

    from .common import RESULTS, ROLES, append_jsonl, configure, environment, install_replay, read_jsonl  # noqa: E402

    configure()
    install_replay()
    from app.core.vectorstore import warm_up  # noqa: E402

    warm_up()
    from . import conditions as C  # noqa: E402
    from .profiles import ABLATION_PAIRS, PROFILES  # noqa: E402

    C.instrument()
    out = RESULTS / "matrix_local.jsonl"
    (RESULTS / "environment_local.json").write_text(json.dumps(environment(), indent=1), encoding="utf-8")

    if args.pairs == "all":
        pairs = [(r, p) for r in ROLES for p in PROFILES]
    elif args.pairs == "ablation":
        pairs = list(ABLATION_PAIRS)
    else:
        pairs = [("Data Scientist", "data_intermediate")]

    done = {(r["condition"], r["role"], r["profile"]) for r in read_jsonl(out) if not r.get("error")}
    new = 0
    for cond in args.conditions.split(","):
        for role, pkey in pairs:
            if (cond, role, pkey) in done:
                continue
            t0 = time.time()
            rec = {"condition": cond, "role": role, "profile": pkey, "llm": "local",
                   "started": time.strftime("%Y-%m-%d %H:%M:%S")}
            try:
                rec.update(C.evaluate(cond, role, pkey, PROFILES[pkey]))
            except Exception as e:  # keep going; the failure itself is a result
                rec["error"] = f"{type(e).__name__}: {e}"
                traceback.print_exc()
            append_jsonl(out, rec)
            new += 1
            m = rec.get("metrics", {})
            print(f"[{cond}] {role} / {pkey}: {rec.get('seconds', '-')}s, steps={m.get('n_steps')}, "
                  f"cov={m.get('coverage_top5')}, passed={rec.get('critique', {}).get('passed')} "
                  f"{'ERROR ' + rec['error'] if rec.get('error') else ''}", flush=True)
            if args.limit and new >= args.limit:
                raise SystemExit(0)
    print("done")


if __name__ == "__main__":
    main()
