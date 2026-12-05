"""Objective plan metrics, computed the same way for the system, its ablations and the baselines.

The metrics deliberately do not call the Verifier: they are re-implemented here from the taxonomy,
the catalogue and the frozen market data, so a baseline is not judged by the system's own rubric.
"""
from functools import lru_cache

from app.agents.market_agent import _scan_description
from app.core.taxonomy import _alias_index, load_taxonomy
from app.core.vectorstore import courses_collection

MAX_STEP_WEEKS = 8.0
MIN_STEP_WEEKS = 0.5
MAX_TOTAL_WEEKS = 40.0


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
            "resources": [{"id": r.course_id, "title": r.title, "url": r.url} for r in s.resources],
        } for s in path.steps],
        "total_weeks": float(path.total_weeks),
    }


def score_plan(plan: dict, gap_report, profile) -> dict:
    steps = plan["steps"]
    tax = load_taxonomy()
    cat = catalog()
    gaps = {g.skill_id: g for g in gap_report.gaps}
    top5 = [g.skill_id for g in gap_report.gaps[:5]]
    have = {s.skill_id for s in profile.skills}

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

    # resources
    res_total = res_in_catalog = res_right_skill = res_youtube = 0
    urls = []
    for s in steps:
        for r in s["resources"]:
            res_total += 1
            url = (r.get("url") or "").rstrip("/")
            urls.append(r.get("url") or "")
            if any(h in url for h in ("youtube.com/", "youtu.be/")):
                res_youtube += 1
            in_cat = r.get("id") in cat["ids"] or url in cat["urls"]
            if in_cat:
                res_in_catalog += 1
                cat_skill = cat["skill_by_id"].get(r.get("id")) or cat["skill_by_url"].get(url)
                if s["skill_id"] and cat_skill == s["skill_id"]:
                    res_right_skill += 1

    weeks = [s["weeks"] for s in steps if s.get("weeks") is not None]
    bad_weeks = sum(1 for w in weeks if not MIN_STEP_WEEKS <= w <= MAX_STEP_WEEKS)
    total = plan.get("total_weeks")
    if total is None and weeks:
        total = round(sum(weeks), 1)

    return {
        "n_steps": len(steps),
        "n_unmapped_steps": len(ids) - len(mapped),
        "prereq_pairs": pairs,
        "prereq_violations": violations,
        "coverage_top5": (len([i for i in top5 if i in position]) / len(top5)) if top5 else None,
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
        "total_week_violation": bool(total is not None and total > MAX_TOTAL_WEEKS),
        "urls": urls,
    }
