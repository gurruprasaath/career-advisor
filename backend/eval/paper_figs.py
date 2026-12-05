"""Figures for the paper from the measured results (grayscale, Times New Roman, IEEE column width)."""
import json
import statistics as st
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

R = Path(__file__).resolve().parent / "results"
plt.rcParams.update({"font.family": "Times New Roman", "font.size": 8})

# latency
g = [json.loads(x) for x in (R / "latency_groq.jsonl").read_text(encoding="utf-8").splitlines()]
l = [json.loads(x) for x in (R / "latency_local.jsonl").read_text(encoding="utf-8").splitlines()]
groups = [("Groq first, clean runs", [r["seconds"] for r in g if not r["groq_fell_back_to_ollama"]]),
          ("Groq first, all runs", [r["seconds"] for r in g]),
          ("Local only, warm", [r["seconds"] for r in l if not r["cold"]]),
          ("Local only, cold", [r["seconds"] for r in l if r["cold"]])]
fig, ax = plt.subplots(figsize=(3.3, 1.5))
for i, (name, v) in enumerate(groups[::-1]):
    m = st.median(v)
    ax.barh(i, m, color="#555555" if "Groq" in name else "#BBBBBB", edgecolor="black", linewidth=0.5)
    ax.plot([min(v), max(v)], [i, i], color="black", lw=1.2)
    ax.text(max(v) + 0.8, i, f"{m:.1f} s (n={len(v)})", va="center", fontsize=7)
ax.set_yticks(range(4)); ax.set_yticklabels([n for n, _ in groups[::-1]], fontsize=7)
ax.set_xlabel("Full advisory run time (s)"); ax.set_xlim(0, 56)
ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout(); fig.savefig(R / "fig_latency.png", dpi=300)

# threshold study
t = json.loads((R / "threshold_study.json").read_text(encoding="utf-8"))["summary"]
fig, ax = plt.subplots(figsize=(3.3, 1.9))
w = 0.38
for i, s in enumerate(t):
    for k, (key, mm, col, hatch) in enumerate((("old", "old_gaps_min_max", "white", "///"), ("new", "new_gaps_min_max", "#555555", ""))):
        med = s[f"{key}_gaps_median"]; lo, hi = s[mm]
        x = i + (k - 0.5) * w
        ax.bar(x, med, w, color=col, edgecolor="black", linewidth=0.5, hatch=hatch, label=("15% rule" if key == "old" else "Frequency floor + top 15") if i == 0 else None)
        ax.plot([x, x], [lo, hi], color="black", lw=1)
ax.set_xticks(range(len(t)))
ax.set_xticklabels([s["role"].replace(" ", "\n", 1) + ("*" if s["split"] == "tuning" else "") for s in t], fontsize=6)
ax.set_ylabel("Eligible gaps")
ax.legend(frameon=False, fontsize=6.5, loc="upper right")
ax.spines[["top", "right"]].set_visible(False)
fig.tight_layout(); fig.savefig(R / "fig_threshold.png", dpi=300)
print("ok")
