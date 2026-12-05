"""Gap-threshold study (no LLM calls): the original 15%-of-postings rule versus the frequency floor
(freq >= 2, 15 most frequent skills) on the frozen market data, for every role and learner profile.

The rule was changed during development after failures on three roles (Cybersecurity Analyst, Data Engineer,
Full-Stack Developer). The other three roles were never used for tuning and serve as the held-out set.

    .venv\\Scripts\\python.exe -m eval.threshold_study   (needs eval/results/profile_v2_*.json from run_matrix)
"""
import json
import statistics

from .common import HELD_OUT_ROLES, RESULTS, ROLES, TUNING_ROLES, configure, install_replay, profile_path

configure()
install_replay()
from app.agents.market_agent import analyse_market  # noqa: E402
from app.core.gap_engine import compute_gaps  # noqa: E402
from app.core.taxonomy import load_taxonomy  # noqa: E402
from app.schemas import MASTERY_SCORE, StudentProfile  # noqa: E402

from .profiles import PROFILES  # noqa: E402


def eligible_gaps(profile, demand, required_levels, min_freq=None, min_share=None, top_n=None):
    tax = load_taxonomy()
    have = {s.skill_id: MASTERY_SCORE[s.level] for s in profile.skills}
    cands = demand.skills
    if min_freq is not None:
        cands = [c for c in cands if c.frequency >= min_freq]
    if min_share is not None:
        cands = [c for c in cands if c.share >= min_share]
    if top_n:
        cands = cands[:top_n]
    gaps = 0
    for c in cands:
        if c.skill_id not in tax:
            continue
        need = MASTERY_SCORE[required_levels.get(c.skill_id, "intermediate")]
        if need - have.get(c.skill_id, 0.0) > 0:
            gaps += 1
    return len(cands), gaps


def main() -> None:
    profiles = {}
    for key in PROFILES:
        d = json.loads(profile_path(key).read_text(encoding="utf-8"))
        profiles[key] = StudentProfile(**d["profile"])

    rows = []
    for role in ROLES:
        demand, req, _ = analyse_market(role)
        for key, prof in profiles.items():
            p = prof.model_copy(update={"target_role": role})
            old_c, old_g = eligible_gaps(p, demand, req, min_share=0.15)
            new_c, new_g = eligible_gaps(p, demand, req, min_freq=2, top_n=15)
            system = len(compute_gaps(p, demand, req).gaps)  # the production function, as a cross-check
            assert system == new_g, (role, key, system, new_g)
            rows.append({"role": role, "profile": key, "split": "tuning" if role in TUNING_ROLES else "held-out",
                         "n_postings": demand.postings_analysed, "old_candidates": old_c, "old_gaps": old_g,
                         "new_candidates": new_c, "new_gaps": new_g})

    summary = []
    for role in ROLES:
        rr = [r for r in rows if r["role"] == role]
        summary.append({
            "role": role, "split": rr[0]["split"], "n_postings": rr[0]["n_postings"],
            "old_gaps_median": statistics.median(r["old_gaps"] for r in rr),
            "old_gaps_min_max": [min(r["old_gaps"] for r in rr), max(r["old_gaps"] for r in rr)],
            "new_gaps_median": statistics.median(r["new_gaps"] for r in rr),
            "new_gaps_min_max": [min(r["new_gaps"] for r in rr), max(r["new_gaps"] for r in rr)],
            "profiles_with_no_gap_old": sum(1 for r in rr if r["old_gaps"] == 0),
            "profiles_with_no_gap_new": sum(1 for r in rr if r["new_gaps"] == 0),
        })

    # sensitivity of the new rule to its two parameters (median eligible gaps over the held-out roles)
    sens = []
    for mf in (1, 2, 3, 5):
        for tn in (10, 15, 20):
            vals = []
            for role in sorted(HELD_OUT_ROLES):
                demand, req, _ = analyse_market(role)
                for prof in profiles.values():
                    vals.append(eligible_gaps(prof, demand, req, min_freq=mf, top_n=tn)[1])
            sens.append({"min_freq": mf, "top_n": tn, "median_gaps_held_out": statistics.median(vals)})

    (RESULTS / "threshold_study_v2.json").write_text(json.dumps({"rows": rows, "summary": summary, "sensitivity": sens}, indent=1),
                                                  encoding="utf-8")
    print(f"{'role':24s} {'split':9s} {'N':>3s} {'old gaps (med, min-max)':>26s} {'new gaps (med, min-max)':>26s}")
    for s in summary:
        print(f"{s['role']:24s} {s['split']:9s} {s['n_postings']:3d} "
              f"{s['old_gaps_median']:>8} {str(s['old_gaps_min_max']):>16}   {s['new_gaps_median']:>8} {str(s['new_gaps_min_max']):>16}")


if __name__ == "__main__":
    main()
