"""Gap-identification stability: deterministic Skill-Gap Engine vs. an LLM that is asked for the gaps directly.

For every (role, learner profile) pair the LLM judge is asked three times for the five most important missing
skills (same prompt, same inputs). We report the mean pairwise Jaccard similarity of the three top-5 lists
(1.0 = identical every time) and the overlap with the deterministic engine's top 5.
The deterministic engine is also run three times to confirm it returns identical output.

Note (v2): chat_json decodes at temperature 0, seed 42, schema-constrained, so the three repeats measure decoding
determinism, not LLM variability. v1 numbers (Groq, temperature 0.2) are not comparable. The study is to be redesigned.

    .venv/Scripts/python -m eval.gap_stability
"""
import itertools
import json
import statistics

from pydantic import BaseModel


PROMPT = """You are a career advisor. A student with the resume below wants to become a {role}.

Resume:
{resume}

Skills you may choose from (id: name):
{skills}

Name the 5 most important skills the student is missing for this role, most important first.
Return ONLY JSON: {{"missing_skills": ["<skill id>", "<skill id>", "<skill id>", "<skill id>", "<skill id>"]}}"""


def main() -> None:
    from .common import RESULTS, ROLES, configure, install_replay  # noqa: E402

    configure()
    install_replay()
    from app.agents.market_agent import analyse_market  # noqa: E402
    from app.core.gap_engine import compute_gaps  # noqa: E402
    from app.core.llm import chat_json  # noqa: E402
    from app.core.taxonomy import load_taxonomy  # noqa: E402
    from app.schemas import StudentProfile  # noqa: E402

    from .profiles import PROFILES  # noqa: E402

    class Missing(BaseModel):
        missing_skills: list[str] = []

    tax = load_taxonomy()
    skill_list = "\n".join(f"{n.id}: {n.name}" for n in tax.values())
    REPEATS = 3


    def jaccard(a, b):
        a, b = set(a), set(b)
        return len(a & b) / len(a | b) if a | b else 1.0


    rows = []
    for role in ROLES:
        demand, req, _ = analyse_market(role)
        for key, spec in PROFILES.items():
            d = json.loads((RESULTS / f"profile_{key}.json").read_text(encoding="utf-8"))
            prof = StudentProfile(**d["profile"]).model_copy(update={"target_role": role})
            det = [[g.skill_id for g in compute_gaps(prof, demand, req).gaps[:5]] for _ in range(REPEATS)]
            det_stable = all(x == det[0] for x in det)
            runs = []
            for _ in range(REPEATS):
                try:
                    data = chat_json(PROMPT.format(role=role, resume=spec["resume"], skills=skill_list), Missing)
                    ids = [i for i in data.missing_skills if i in tax][:5]
                except ValueError:  # no valid JSON after the retry: an empty run (LLMUnavailable still surfaces)
                    ids = []
                runs.append(ids)
            pair_j = [jaccard(x, y) for x, y in itertools.combinations(runs, 2)]
            rows.append({
                "role": role, "profile": key, "deterministic_identical_across_runs": det_stable,
                "llm_runs": runs, "llm_mean_pairwise_jaccard": round(statistics.mean(pair_j), 3),
                "llm_vs_deterministic_jaccard": round(statistics.mean(jaccard(r, det[0]) for r in runs), 3),
                "llm_empty_runs": sum(1 for r in runs if not r),
            })
            print(role, key, rows[-1]["llm_mean_pairwise_jaccard"], rows[-1]["llm_vs_deterministic_jaccard"], flush=True)

    summary = {
        "pairs": len(rows),
        "deterministic_always_identical": all(r["deterministic_identical_across_runs"] for r in rows),
        "llm_mean_pairwise_jaccard": round(statistics.mean(r["llm_mean_pairwise_jaccard"] for r in rows), 3),
        "llm_vs_deterministic_jaccard": round(statistics.mean(r["llm_vs_deterministic_jaccard"] for r in rows), 3),
        "llm_pairs_with_any_identical_triplet": sum(1 for r in rows if r["llm_mean_pairwise_jaccard"] == 1.0),
    }
    (RESULTS / "gap_stability_v2.json").write_text(json.dumps({"rows": rows, "summary": summary}, indent=1), encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
