"""Fault injection: do the Verifier's deterministic rule checks catch deliberately broken plans? (no LLM calls)

Each delivered full-system plan is corrupted in four ways and passed through verifier._hard_checks:
  prereq     swap a step with one of its prerequisites          -> expects a Feasibility issue
  fake_res   replace a resource id with an invented one          -> expects a Groundedness issue
  drop_top   remove the step for the top-priority gap            -> expects a Coverage issue
  weeks      set one step to 20 weeks                            -> expects a Realism issue
    .venv\\Scripts\\python.exe -m eval.fault_injection
"""
import copy
import json
from collections import Counter

from .common import RESULTS, configure, install_replay, read_jsonl

configure()
install_replay()
from app.agents.market_agent import analyse_market  # noqa: E402
from app.agents.verifier_agent import _hard_checks  # noqa: E402
from app.core.gap_engine import compute_gaps  # noqa: E402
from app.core.taxonomy import load_taxonomy  # noqa: E402
from app.schemas import LearningPath, PathResource, PathStep, StudentProfile  # noqa: E402

tax = load_taxonomy()


def to_path(plan, role):
    steps = [PathStep(order=i + 1, skill_id=s["skill_id"], skill_name=s["name"], objective="x", estimated_weeks=s["weeks"],
                      resources=[PathResource(course_id=r["id"], title=r["title"], provider="", url=r["url"]) for r in s["resources"]])
             for i, s in enumerate(plan["steps"])]
    return LearningPath(target_role=role, steps=steps, total_weeks=sum(s.estimated_weeks for s in steps))


def renumber(p):
    for i, s in enumerate(p.steps):
        s.order = i + 1
    return p


def perturb(path, kind, top_id):
    p = copy.deepcopy(path)
    if kind == "prereq":
        pos = {s.skill_id: i for i, s in enumerate(p.steps)}
        for i, s in enumerate(p.steps):
            pre = [x for x in tax[s.skill_id].prerequisites if x in pos and pos[x] < i]
            if pre:
                j = pos[pre[0]]
                p.steps[i], p.steps[j] = p.steps[j], p.steps[i]
                return renumber(p)
        return None  # plan has no ordered prerequisite pair to break
    if kind == "fake_res":
        p.steps[0].resources[0].course_id = "course-9999"
        p.steps[0].resources[0].url = "https://example.org/invented"
        return p
    if kind == "drop_top":
        if top_id not in [s.skill_id for s in p.steps]:
            return None
        p.steps = [s for s in p.steps if s.skill_id != top_id]
        return renumber(p)
    if kind == "weeks":
        p.steps[0].estimated_weeks = 20.0
        p.total_weeks = sum(s.estimated_weeks for s in p.steps)
        return p


def main() -> None:
    dim = {"prereq": "feasibility", "fake_res": "groundedness", "drop_top": "coverage", "weeks": "realism"}
    caught, total, clean_flagged, clean_total = Counter(), Counter(), 0, 0
    for r in read_jsonl(RESULTS / "matrix_local.jsonl"):
        if r["condition"] != "full" or r.get("error"):
            continue
        d = json.loads((RESULTS / f"profile_{r['profile']}.json").read_text(encoding="utf-8"))
        prof = StudentProfile(**d["profile"]).model_copy(update={"target_role": r["role"]})
        demand, req, _ = analyse_market(r["role"])
        gr = compute_gaps(prof, demand, req)
        path = to_path(r["plan"], r["role"])
        caps, issues = _hard_checks(path, gr, prof)
        clean_total += 1
        clean_flagged += bool(issues)
        for kind in dim:
            bad = perturb(path, kind, gr.gaps[0].skill_id)
            if bad is None:
                continue
            caps, issues = _hard_checks(bad, gr, prof)
            total[kind] += 1
            caught[kind] += caps[dim[kind]] < 5.0
    res = {"clean_plans": clean_total, "clean_plans_flagged": clean_flagged,
           "injected": dict(total), "caught": {k: int(v) for k, v in caught.items()}}
    (RESULTS / "fault_injection.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(res)


if __name__ == "__main__":
    main()
