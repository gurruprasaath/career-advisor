"""Summaries and figures from the raw evaluation records (run with a Python that has numpy + matplotlib).

    python -m eval.analyze
Reads eval/results/*.jsonl|json, writes eval/results/summary.md, summary.json and figures in eval/results/figs/.
"""
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

RESULTS = Path(__file__).resolve().parent / "results"
FIGS = RESULTS / "figs"
FIGS.mkdir(exist_ok=True)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from eval.profiles import ABLATION_PAIRS  # noqa: E402

CONDS = ["full", "no_verifier", "no_rule_caps", "no_retrieval", "single_prompt", "popularity"]
LABEL = {"full": "Full system", "no_verifier": "No Verifier", "no_rule_caps": "No rule caps",
         "no_retrieval": "No retrieval", "single_prompt": "Single prompt", "popularity": "Popularity list"}


def read_jsonl(p):
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


recs = [r for r in read_jsonl(RESULTS / "matrix_local.jsonl")]
errors = [r for r in recs if r.get("error")]
recs = [r for r in recs if not r.get("error")]
url_status = json.loads((RESULTS / "url_status.json").read_text(encoding="utf-8")) if (RESULTS / "url_status.json").exists() else {}
ablation_pairs = set(ABLATION_PAIRS)
by = defaultdict(dict)  # cond -> (role, profile) -> record
for r in recs:
    by[r["condition"]][(r["role"], r["profile"])] = r


def url_counts(r):
    c = Counter(url_status.get(u, "unchecked") for u in r["metrics"]["urls"] if u)
    ok = c["exists"] + c["resolves"]
    return ok, c["dead"], c["blocked"] + c["unknown-403"] + sum(v for k, v in c.items() if k.startswith("unknown")), c["unchecked"]


def agg(rs):
    """Aggregate metrics over a list of records (micro-averages where a ratio is over items)."""
    n = len(rs)
    if not n:
        return None
    M = [r["metrics"] for r in rs]
    ok = dead = blocked = unchecked = 0
    for r in rs:
        a, b, c, d = url_counts(r)
        ok += a; dead += b; blocked += c; unchecked += d
    res_total = sum(m["resources_total"] for m in M)
    steps = sum(m["n_steps"] for m in M)
    mapped = sum(m["n_steps"] - m["n_unmapped_steps"] for m in M)
    pairs = sum(m["prereq_pairs"] for m in M)
    cov = [m["coverage_top5"] for m in M if m["coverage_top5"] is not None]
    weeks = [m["total_weeks"] for m in M if m["total_weeks"] is not None]
    wk_known = [m for m in M if m["total_weeks"] is not None]
    crit = [r["critique"] for r in rs if "critique" in r]
    return {
        "n": n,
        "steps_mean": round(steps / n, 2),
        "prereq_violations_per_plan": round(sum(m["prereq_violations"] for m in M) / n, 2),
        "plans_with_prereq_violation_%": round(100 * sum(1 for m in M if m["prereq_violations"] > 0) / n, 1),
        "coverage_top5_mean": round(statistics.mean(cov), 3) if cov else None,
        "steps_outside_gap_list_%": round(100 * sum(m["steps_outside_gap_list"] for m in M) / max(mapped, 1), 1),
        "unmapped_steps_%": round(100 * sum(m["n_unmapped_steps"] for m in M) / max(steps, 1), 1),
        "resources_per_plan": round(res_total / n, 1),
        "resources_from_catalog_%": round(100 * sum(m["resources_in_catalog"] for m in M) / max(res_total, 1), 1),
        "resources_youtube_%": round(100 * sum(m["resources_youtube"] for m in M) / max(res_total, 1), 1),
        "urls_ok_%": round(100 * ok / max(ok + dead + blocked + unchecked, 1), 1),
        "urls_dead_%": round(100 * dead / max(ok + dead + blocked + unchecked, 1), 1),
        "urls_blocked_%": round(100 * blocked / max(ok + dead + blocked + unchecked, 1), 1),
        "urls_unchecked_%": round(100 * unchecked / max(ok + dead + blocked + unchecked, 1), 1),
        "plans_with_dead_url_%": round(100 * sum(1 for r in rs if url_counts(r)[1] > 0) / n, 1),
        "steps_without_resources_%": round(100 * sum(m["steps_without_resources"] for m in M) / max(steps, 1), 1),
        "total_weeks_median": statistics.median(weeks) if weeks else None,
        "plans_with_week_violation_%": round(100 * sum(1 for m in wk_known if m["step_week_violations"] or m["total_week_violation"]) / len(wk_known), 1) if wk_known else None,
        "fgcr_mean": round(statistics.mean(c["mean"] for c in crit), 2) if crit else None,
        "pass_rate_%": round(100 * sum(1 for c in crit if c["passed"]) / len(crit), 1) if crit else None,
        "revisions_mean": round(statistics.mean(r["revisions"] for r in rs if "critique" in r), 2) if crit else None,
        "seconds_mean": round(statistics.mean(r["seconds"] for r in rs), 1),
        "llm_calls_mean": round(statistics.mean(r["llm_calls"] for r in rs), 1),
    }


def per_pair_values(cond, pairs, fn):
    out = {}
    for p in pairs:
        r = by[cond].get(p)
        if r:
            out[p] = fn(r)
    return out


def boot_ci(diffs, reps=10000, seed=0):
    d = np.array(diffs, float)
    if len(d) == 0:
        return None
    rng = np.random.default_rng(seed)
    means = [rng.choice(d, len(d)).mean() for _ in range(reps)]
    return [round(float(np.percentile(means, 2.5)), 3), round(float(np.percentile(means, 97.5)), 3), round(float(d.mean()), 3)]


all_pairs = sorted(by["full"])
summary = {"n_error_records": len(errors), "errors": [f"{e['condition']} {e['role']}/{e['profile']}: {e['error'][:80]}" for e in errors]}
summary["full_all_pairs"] = agg([by["full"][p] for p in all_pairs])
summary["ablation_subset"] = {}
common = [p for p in ABLATION_PAIRS if all(p in by[c] for c in ("full", "no_verifier", "no_rule_caps", "no_retrieval"))]
for c in ("full", "no_verifier", "no_rule_caps", "no_retrieval"):
    summary["ablation_subset"][c] = agg([by[c][p] for p in common])
summary["ablation_pairs_used"] = len(common)
summary["baselines_all_pairs"] = {}
common_b = [p for p in all_pairs if p in by["single_prompt"] and p in by["popularity"]]
for c in ("full", "single_prompt", "popularity"):
    summary["baselines_all_pairs"][c] = agg([by[c][p] for p in common_b])
summary["baseline_pairs_used"] = len(common_b)

# paired differences (condition - full) with bootstrap 95% CI
def cov(r):
    return r["metrics"]["coverage_top5"]


def dead_rate(r):
    ok, dead, blocked, unchecked = url_counts(r)
    return dead / max(ok + dead, 1)


def viol(r):
    return r["metrics"]["prereq_violations"]


def outside(r):
    m = r["metrics"]
    return m["steps_outside_gap_list"] / max(m["n_steps"] - m["n_unmapped_steps"], 1)


paired = {}
for c, pairs in (("single_prompt", common_b), ("popularity", common_b), ("no_verifier", common), ("no_rule_caps", common), ("no_retrieval", common)):
    for name, fn in (("coverage_top5", cov), ("dead_url_rate", dead_rate), ("prereq_violations", viol), ("steps_outside_gap_list", outside)):
        d = []
        for p in pairs:
            if p in by[c] and p in by["full"]:
                a, b = fn(by[c][p]), fn(by["full"][p])
                if a is not None and b is not None:
                    d.append(a - b)
        paired[f"{c} - full | {name}"] = boot_ci(d)
summary["paired_differences_vs_full_[low,high,mean]"] = paired

(RESULTS / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


def md_table(title, groups):
    keys = list(next(iter(groups.values())).keys())
    lines = [f"### {title}", "", "| metric | " + " | ".join(LABEL[g] for g in groups) + " |", "|---|" + "---|" * len(groups)]
    for k in keys:
        lines.append(f"| {k} | " + " | ".join(str(groups[g][k]) if groups[g] else "-" for g in groups) + " |")
    return "\n".join(lines) + "\n"


md = [md_table(f"Baselines on the same {len(common_b)} (role, profile) pairs", summary["baselines_all_pairs"]),
      md_table(f"Ablations on the same {len(common)} pairs", summary["ablation_subset"]),
      "### Paired differences vs the full system (bootstrap 95% CI: low, high, mean)\n\n```\n"
      + "\n".join(f"{k}: {v}" for k, v in paired.items()) + "\n```\n"]
(RESULTS / "summary.md").write_text("\n".join(md), encoding="utf-8")
print("\n".join(md))
print("errors:", summary["n_error_records"])

# ------------------------------------------------------------------ figures (Times New Roman, grayscale)
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

plt.rcParams.update({"font.family": "Times New Roman", "font.size": 9})
conds = [c for c in ("full", "single_prompt", "popularity") if summary["baselines_all_pairs"].get(c)]
fig, axes = plt.subplots(1, 3, figsize=(7.0, 2.3))
shades = {"full": "#222222", "single_prompt": "#888888", "popularity": "#CCCCCC"}
for ax, (key, title) in zip(axes, (("coverage_top5_mean", "Top-5 gap coverage"),
                                   ("urls_dead_%", "Dead resource URLs (%)"),
                                   ("steps_outside_gap_list_%", "Steps outside gap list (%)"))):
    vals = [summary["baselines_all_pairs"][c][key] or 0 for c in conds]
    ax.bar(range(len(conds)), vals, color=[shades[c] for c in conds], edgecolor="black", linewidth=0.6)
    ax.set_xticks(range(len(conds)))
    ax.set_xticklabels([LABEL[c].replace(" ", "\n") for c in conds], fontsize=8)
    ax.set_title(title, fontsize=9)
    for i, v in enumerate(vals):
        ax.text(i, v, f"{v:g}", ha="center", va="bottom", fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout()
fig.savefig(FIGS / "baselines.png", dpi=300)
print("figure written")
