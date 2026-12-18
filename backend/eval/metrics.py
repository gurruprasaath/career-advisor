"""Objective plan metrics, computed the same way for the system, its ablations and the baselines.

The metrics deliberately do not call the Verifier: they are re-implemented here from the taxonomy,
the catalogue and the frozen market data, so a baseline is not judged by the system's own rubric.
They also own their constants and week caps instead of importing the verifier's rule module, so a
"false pass" (a delivered step still in `flagged_skills`) is judged by an independent checker.
tests/test_eval_metrics.py asserts the values agree with the verifier's.
"""
from functools import lru_cache

from app.agents.market_agent import _scan_description
from app.core import catalog as catalog_store
from app.core.taxonomy import _alias_index, load_taxonomy, subtopics_for
from app.core.vectorstore import courses_collection

HOURS_PER_SUBTOPIC = 7.5
WEEKLY_LOAD_SLACK = 1.5
LEVEL_JUMP_MIN_WEEKS = 2.0
MIN_STEP_WEEKS = 0.5
BASE_STEP_WEEKS = 8.0
BASE_TOTAL_WEEKS = 40.0


def _scale(hours) -> float:
    """Fewer study hours stretch the caps: 1x at 10 h/week or more, 10/h below; hours under 1 count as 1."""
    return max(1.0, 10 / max(hours, 1))


def max_step_weeks(hours) -> float:
    return BASE_STEP_WEEKS * _scale(hours)


def max_total_weeks(hours) -> float:
    return BASE_TOTAL_WEEKS * _scale(hours)


@lru_cache
def catalog() -> dict:
    got = courses_collection().get()
    ids = got["ids"]
    meta = got["metadatas"]
    return {
        "ids": set(ids),
        "urls": {m["url"].rstrip("/") for m in meta},
        "skill_by_id": {i: m["skill_id"] for i, m in zip(ids, meta)},
        "skill_by_url": {m["url"].rstrip("/"): m["skill_id"] for m in meta},
    }


def map_skill(name: str):
    """Free-text skill name -> taxonomy id (exact name/alias first, then whole-word scan), or None."""
    key = (name or "").strip().lower()
    if key in _alias_index():
        return _alias_index()[key]
    found = _scan_description(name or "")
    return found[0]["skill_id"] if found else None


def plan_from_path(path) -> dict:
    """Normalise a system LearningPath into the common plan format."""
    return {
        "steps": [{
            "order": s.order, "skill_id": s.skill_id, "name": s.skill_name,
            "weeks": float(s.estimated_weeks),
            "subtopics": [{"id": t.id, "level": t.level} for t in s.subtopics],
            "resources": [{"id": r.course_id, "title": r.title, "url": r.url} for r in s.resources],
        } for s in path.steps],
        "total_weeks": float(path.total_weeks),
    }


def score_plan(plan: dict, gap_report, profile, set_aside_ids=frozenset()) -> dict:
    steps = plan["steps"]
    tax = load_taxonomy()
    cat = catalog()
    gaps = {g.skill_id: g for g in gap_report.gaps}
    top5 = [g.skill_id for g in gap_report.gaps[:5]]
    have = {s.skill_id for s in profile.skills}
    hours = max(getattr(profile, "hours_per_week", 10) or 1, 1)
    dead = catalog_store.dead_ids()
    skills_with_courses = {s for i, s in cat["skill_by_id"].items() if i not in dead}  # alive courses only
    flagged = []  # unique skill ids of delivered steps that fail any rule this module can check

    def flag(sid):
        if sid and sid not in flagged:
            flagged.append(sid)

    ids = [s["skill_id"] for s in steps]
    mapped = [i for i in ids if i]
    position = {s["skill_id"]: k for k, s in enumerate(steps) if s["skill_id"]}

    # prerequisite-order violations among the skills that appear in the plan
    pairs = violations = 0
    for sid, k in position.items():
        for pre in (tax[sid].prerequisites if sid in tax else []):
            if pre in position:
                pairs += 1
                if position[pre] > k:
                    violations += 1
                    flag(sid)

    # resources
    res_total = res_in_catalog = res_right_skill = res_youtube = n_dead = 0
    urls = []
    for s in steps:
        if not s["resources"] and s["skill_id"] in skills_with_courses:
            flag(s["skill_id"])
        for r in s["resources"]:
            res_total += 1
            url = (r.get("url") or "").rstrip("/")
            urls.append(r.get("url") or "")
            if any(h in url for h in ("youtube.com/", "youtu.be/")):
                res_youtube += 1
            # like the verifier, a resource that carries an id is judged by that id alone; only an
            # id-less resource (a baseline) falls back to its URL
            if r.get("id"):
                in_cat = r["id"] in cat["ids"]
                cat_skill = cat["skill_by_id"].get(r["id"])
            else:
                in_cat = url in cat["urls"]
                cat_skill = cat["skill_by_url"].get(url)
            if in_cat:
                res_in_catalog += 1
                if s["skill_id"] and cat_skill == s["skill_id"]:
                    res_right_skill += 1
                else:
                    flag(s["skill_id"])
            else:
                flag(s["skill_id"])
            if r.get("id") in dead:
                n_dead += 1
                flag(s["skill_id"])

    # sub-topics, load and level rules, per step
    not_curated = load_over = jumps = bad_weeks = 0
    for s in steps:
        sid, subs, w = s["skill_id"], s.get("subtopics") or [], s.get("weeks")
        curated = {t.id for t in subtopics_for(sid)} if sid else set()
        bad = [t for t in subs if t["id"] not in curated]
        not_curated += len(bad)
        if bad:
            flag(sid)
        if w is None:
            continue
        if not MIN_STEP_WEEKS <= w <= max_step_weeks(hours):
            bad_weeks += 1
            flag(sid)
        if subs and w > 0 and len(subs) * HOURS_PER_SUBTOPIC / w > WEEKLY_LOAD_SLACK * hours:
            load_over += 1
            flag(sid)
        if {"beginner", "advanced"} <= {t["level"] for t in subs} and w < LEVEL_JUMP_MIN_WEEKS:
            jumps += 1
            flag(sid)

    weeks = [s["weeks"] for s in steps if s.get("weeks") is not None]
    total = plan.get("total_weeks")
    if total is None and weeks:
        total = round(sum(weeks), 1)
    # the verifier sums the step weeks, so the independent check does too (the plan's own total can disagree)
    checked_total = round(sum(weeks), 1) if weeks else total

    uncovered = [i for i in top5 if i not in position and i not in set_aside_ids]

    return {
        "n_steps": len(steps),
        "n_unmapped_steps": len(ids) - len(mapped),
        "prereq_pairs": pairs,
        "prereq_violations": violations,
        "coverage_top5": (len([i for i in top5 if i in position]) / len(top5)) if top5 else None,
        "coverage_after_set_aside": ((len(top5) - len(uncovered)) / len(top5)) if top5 else None,
        "uncovered_gap_skills": uncovered,
        "n_top5": len(top5),
        "steps_outside_gap_list": len([i for i in mapped if i not in gaps]),
        "steps_already_held": len([i for i in mapped if i in have and i not in gaps]),
        "resources_total": res_total,
        "resources_in_catalog": res_in_catalog,
        "resources_right_skill": res_right_skill,
        "resources_youtube": res_youtube,
        "steps_without_resources": len([s for s in steps if not s["resources"]]),
        "total_weeks": total,
        "step_week_violations": bad_weeks,
        "total_week_violation": bool(checked_total is not None and checked_total > max_total_weeks(hours)),
        "subtopics_not_curated": not_curated,
        "weekly_load_violations": load_over,
        "level_jump_violations": jumps,
        "dead_link_resources": n_dead,
        "flagged_skills": flagged,
        "urls": urls,
    }
