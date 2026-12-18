"""Experimental conditions: the full system, three ablations and two baselines.

All system conditions call the real agents (planner, curator, verifier; the curator makes no LLM call); the ablations only switch one
component off, by replacing a single function for the duration of the run.

v2 baseline protocol: single_prompt and no_retrieval call chat_json (temperature 0, seed 42, schema-constrained, one
validation retry); single_prompt uses num_predict 4096. The schema fields have defaults, so a baseline may emit empty
values instead of failing. v1 baselines used free-form JSON parsing, so the two are not directly comparable.
"""
import json
import time
from contextlib import contextmanager
from functools import lru_cache

import app.agents.planner_agent as planner
import app.agents.profile_agent as profile_agent
import app.agents.review_agent as review_agent
import app.agents.verifier_agent as verifier
import app.core.llm as llm_mod
from langgraph.graph import END, StateGraph
from pydantic import BaseModel
from app.agents.market_agent import analyse_market
from app.core.gap_engine import compute_gaps
from app.core.graph import AdvisorState, plan_node, route_after_verify, verify_node
from app.schemas import PathResource, StudentProfile

from .common import JUDGE_MODEL, profile_path
from .metrics import map_skill, plan_from_path, score_plan


# --------------------------------------------------------------------------------------
# LLM-call instrumentation (counts calls, wall time per agent and which backend served them)
# --------------------------------------------------------------------------------------
CALLS: list = []
_ORIG = {n: getattr(llm_mod, n) for n in ("chat_json", "chat_text")}
# The eval-only baselines call the LLM through these two names so that they are counted too.
single_chat_json = free_chat_json = llm_mod.chat_json


def _make_wrapper(name, orig):
    def wrapper(*a, **k):
        t0 = time.perf_counter()
        try:
            return orig(*a, **k)
        finally:  # the offline judge goes through the verifier's chat_json with its own model
            agent = "judge" if k.get("model") == JUDGE_MODEL else name
            CALLS.append({"agent": agent, "seconds": round(time.perf_counter() - t0, 3)})
    return wrapper


def instrument() -> None:
    """Count every LLM call per agent by wrapping chat_json/chat_text as imported into each agent module."""
    for mod, name in ((planner, "planner"), (verifier, "verifier"),
                      (profile_agent, "profile"), (review_agent, "review")):
        for fn, orig in _ORIG.items():
            if hasattr(mod, fn):
                setattr(mod, fn, _make_wrapper(name, orig))
    g = globals()
    g["single_chat_json"] = _make_wrapper("single_prompt", _ORIG["chat_json"])
    g["free_chat_json"] = _make_wrapper("curator", _ORIG["chat_json"])


def drain_calls() -> list:
    out = list(CALLS)
    CALLS.clear()
    return out


def summarise_calls(calls: list) -> dict:
    per_agent: dict = {}
    for c in calls:
        per_agent[c["agent"]] = round(per_agent.get(c["agent"], 0.0) + c["seconds"], 2)
    return {
        "llm_calls": len(calls),
        "llm_seconds": round(sum(c["seconds"] for c in calls), 2),
        "seconds_by_agent": per_agent,
    }


# --------------------------------------------------------------------------------------
# Shared, learner-independent-of-condition steps
# --------------------------------------------------------------------------------------
_profile_cache: dict = {}


def get_profile(key: str, spec: dict, role: str):
    """Profile extraction does not depend on the role, so it is run once per learner profile."""
    if key not in _profile_cache:
        stored = profile_path(key)
        if stored.exists():  # reuse the extraction that every condition (and every script) is evaluated on
            d = json.loads(stored.read_text(encoding="utf-8"))
            _profile_cache[key] = (StudentProfile(**d["profile"]), d["notes"])
        else:
            profile, notes = profile_agent.build_profile(spec["resume"], role, spec["hours_per_week"], spec["education"])
            stored.write_text(json.dumps({"profile": profile.model_dump(), "notes": notes}, indent=1), encoding="utf-8")
            _profile_cache[key] = (profile, notes)
    profile, notes = _profile_cache[key]
    return profile.model_copy(update={"target_role": role}), notes


def market_and_gaps(profile: StudentProfile, role: str):
    demand, required_levels, _ = analyse_market(role)
    return demand, compute_gaps(profile, demand, required_levels)


# --------------------------------------------------------------------------------------
# Plan -> verify -> revise loop: the real plan/verify nodes and routing from app/core/graph.py
# --------------------------------------------------------------------------------------
@lru_cache
def _loop_graph(verify: bool):
    g = StateGraph(AdvisorState)
    g.add_node("plan", plan_node)
    g.set_entry_point("plan")
    if verify:
        g.add_node("verify", verify_node)
        g.add_edge("plan", "verify")
        g.add_conditional_edges("verify", route_after_verify, {"revise": "plan", "pass": END})
    else:
        g.add_edge("plan", END)
    return g.compile()


def _run_loop(profile, gap_report, verify: bool):
    """Stream the loop graph; returns (final state, attempts, raw_path = the last plan node's output)."""
    final: dict = {}
    attempts = []
    raw = None
    for update in _loop_graph(verify).stream(
            {"profile": profile, "gap_report": gap_report, "revisions": 0, "notes": []}, stream_mode="updates"):
        for node, delta in update.items():
            final.update(delta or {})
            if node == "plan":
                raw = delta["path"]
            elif node == "verify":
                c = delta["critique"]
                attempts.append({"mean": round(c.mean_score, 2), "passed": c.passed})
    return final, attempts, raw


def plan_verify_loop(profile, gap_report, verify=True):
    """-> (delivered_path, critique, revisions, attempts, raw_path); raw_path is what the planner drafted last."""
    final, attempts, raw = _run_loop(profile, gap_report, verify)
    return final["path"], final.get("critique"), final.get("revisions", 0), attempts, raw


# ablation helpers -------------------------------------------------------------------------
@contextmanager
def no_rule_caps():
    """No rules: the rule checker and the repair step are switched off, so the run behaves as if they did not exist.
    Both names are patched in the verifier module: enforce_rules (pass-through, no repair/set-aside) and check_plan
    (verify_plan's final re-check, so `passed` cannot fail on a rule)."""
    orig_enforce, orig_check = verifier.enforce_rules, verifier.check_plan
    verifier.enforce_rules = lambda path, gap_report, profile: verifier.RuleOutcome(path, [], [], [])
    verifier.check_plan = lambda *a, **k: []
    try:
        yield
    finally:
        verifier.enforce_rules, verifier.check_plan = orig_enforce, orig_check


class FreeResource(BaseModel):
    title: str = ""
    provider: str = ""
    url: str = ""


class FreeResources(BaseModel):
    resources: list[FreeResource] = []


class SingleStep(BaseModel):
    skill: str = ""
    objective: str = ""
    estimated_weeks: float | None = None
    resources: list[FreeResource] = []


class SinglePlan(BaseModel):
    steps: list[SingleStep] = []


FREE_RESOURCE_PROMPT = """You are a learning-resource curator. Suggest exactly {k} online learning resources for a student studying "{skill}" ({level} level).
Return ONLY JSON: {{"resources": [{{"title": "...", "provider": "...", "url": "https://..."}}]}}"""


@contextmanager
def no_retrieval():
    """Planner without catalogue retrieval: the LLM proposes resources freely (nothing is looked up)."""
    orig = planner.curate_resources_batch

    def free_one(skill_id, skill_name, depth_score, objective, k=2):
        level = "beginner" if depth_score < 4 else "intermediate" if depth_score < 8 else "advanced"
        try:
            data = free_chat_json(FREE_RESOURCE_PROMPT.format(k=k, skill=skill_name, level=level), FreeResources)
        except ValueError:  # the model never produced valid JSON: this condition gets no resources (LLMUnavailable still surfaces)
            return []
        return [PathResource(course_id=f"gen-{skill_id}-{i}", title=r.title, provider=r.provider or "LLM",
                             url=r.url, free=True)
                for i, r in enumerate(data.resources[:k])]

    def free_resources(items, k=2):
        return {i["skill_id"]: free_one(i["skill_id"], i["skill_name"], i["depth_score"], i["objective"], k)
                for i in items}

    planner.curate_resources_batch = free_resources
    try:
        yield
    finally:
        planner.curate_resources_batch = orig


# --------------------------------------------------------------------------------------
# Conditions
# --------------------------------------------------------------------------------------
def run_system(condition: str, profile, gap_report):
    verify = condition != "no_verifier"
    if condition == "no_rule_caps":
        with no_rule_caps():
            final, attempts, raw = _run_loop(profile, gap_report, verify)
    elif condition == "no_retrieval":
        with no_retrieval():
            final, attempts, raw = _run_loop(profile, gap_report, verify)
    elif condition in ("full", "no_verifier"):
        final, attempts, raw = _run_loop(profile, gap_report, verify)
    else:
        raise ValueError(condition)
    path, critique = final["path"], final.get("critique")
    out = {"plan": plan_from_path(path), "revisions": final.get("revisions", 0), "attempts": attempts,
           "raw_path": raw.model_dump(), "path": path.model_dump()}
    if verify:
        out["repairs"] = list(final.get("repairs", []))
        out["set_aside"] = [a.model_dump() for a in final.get("set_aside", [])]
    if critique is not None:
        out["critique"] = {"feasibility": critique.feasibility, "groundedness": critique.groundedness,
                           "coverage": critique.coverage, "realism": critique.realism,
                           "mean": round(critique.mean_score, 3), "passed": critique.passed,
                           "n_issues": len(critique.issues)}
    return out


SINGLE_PROMPT = """You are a career advisor. A student with the resume below wants to become a {role}. They can study {hours} hours per week.

Resume:
{resume}

Write a learning path of at most 8 steps. For each step give the skill to learn, a one-sentence objective, the estimated number of weeks, and two learning resources (a title and a URL).
Return ONLY JSON:
{{"steps": [{{"skill": "...", "objective": "...", "estimated_weeks": <number>, "resources": [{{"title": "...", "url": "https://..."}}]}}]}}"""


def run_single_prompt(role, spec):
    data = single_chat_json(SINGLE_PROMPT.format(role=role, hours=spec["hours_per_week"], resume=spec["resume"]),
                            SinglePlan, num_predict=4096)
    steps = [{
        "order": k, "skill_id": map_skill(st.skill), "name": st.skill, "weeks": st.estimated_weeks,
        "resources": [{"id": "", "title": r.title, "url": r.url} for r in st.resources[:2]],
    } for k, st in enumerate(data.steps[:8], start=1)]
    return {"plan": {"steps": steps, "total_weeks": None}}


def run_popularity(role, demand):
    """Learner-independent baseline: the role's most-demanded skills, in demand order, each with the first two
    catalogue courses. No gap analysis, no ordering by prerequisites, no duration model."""
    from .metrics import catalog  # noqa: F401  (ensures the catalogue is loaded)
    from app.core.vectorstore import courses_collection
    steps = []
    for k, sd in enumerate(demand.skills[:8], start=1):
        hits = courses_collection().get(where={"skill_id": sd.skill_id})
        res = [{"id": i, "title": m["title"], "url": m["url"]}
               for i, m in zip(hits["ids"][:2], hits["metadatas"][:2])] if hits and hits["ids"] else []
        steps.append({"order": k, "skill_id": sd.skill_id, "name": sd.name, "weeks": None, "resources": res})
    return {"plan": {"steps": steps, "total_weeks": None}}


def evaluate(condition: str, role: str, key: str, spec: dict):
    """Run one condition for one (role, learner profile) pair and return a result record."""
    profile, profile_notes = get_profile(key, spec, role)
    demand, gap_report = market_and_gaps(profile, role)
    drain_calls()
    t0 = time.perf_counter()
    if condition in ("full", "no_verifier", "no_rule_caps", "no_retrieval"):
        out = run_system(condition, profile, gap_report)
    elif condition == "single_prompt":
        out = run_single_prompt(role, spec)
    elif condition == "popularity":
        out = run_popularity(role, demand)
    else:
        raise ValueError(condition)
    seconds = round(time.perf_counter() - t0, 2)
    out["seconds"] = seconds
    out.update(summarise_calls(drain_calls()))
    out["metrics"] = score_plan(out["plan"], gap_report, profile)
    out["gap_summary"] = {"n_gaps": len(gap_report.gaps), "n_postings": demand.postings_analysed,
                          "top5": [g.skill_id for g in gap_report.gaps[:5]],
                          "profile_skills": len(profile.skills), "profile_notes": profile_notes}
    return out
