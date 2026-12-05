import logging
from typing import TypedDict

from ..core.llm import LLMUnavailable, chat_json
from ..core.vectorstore import courses_collection, with_fresh
from ..llm_schemas import CuratorPicks
from ..providers.youtube import search_youtube_videos
from ..schemas import PathResource

log = logging.getLogger(__name__)

CURATOR_PROMPT = """You are a Resource Curator for a learning app.
For each skill below, pick up to {k} of its candidate resources that best fit the
student's depth score and the step objective. Use ONLY candidate ids listed under
that skill; never invent resources.

{skills_block}

Return one entry per skill: {{"picks": [{{"skill_id": "...", "candidate_ids": ["..."]}}]}}
"""


class CurateItem(TypedDict):
    skill_id: str
    skill_name: str
    depth_score: int
    objective: str


def _candidates(item: CurateItem, level: str) -> list[PathResource]:
    pool: dict[str, PathResource] = {}
    # Mock YouTube results (course_id "yt-mock-", returned with no API key) must
    # never enter the pool: they'd be returnable as "curated" via the fallback.
    for res in search_youtube_videos(f"{level} {item['skill_name']}", max_results=5):
        if not res.course_id.startswith("yt-mock-"):
            pool[res.course_id] = res
    hits = with_fresh(courses_collection, lambda c: c.get(where={"skill_id": item["skill_id"]}))
    if hits and hits["ids"]:
        for cid, meta in zip(hits["ids"][:5], hits["metadatas"][:5]):
            pool[cid] = PathResource(course_id=cid, title=meta["title"], provider=meta["provider"],
                                     url=meta["url"], free=bool(meta.get("free", True)))
    return list(pool.values())


def curate_resources_batch(items: list[CurateItem], k: int = 2) -> dict[str, list[PathResource]]:
    """One chat_json call for every skill with more than k candidates (none if no skill has)."""
    result: dict[str, list[PathResource]] = {}
    contested: dict[str, list[PathResource]] = {}
    blocks: list[str] = []
    for item in items:
        d = item["depth_score"]
        level = "beginner" if d < 4 else "intermediate" if d < 8 else "advanced"
        cands = _candidates(item, level)
        result[item["skill_id"]] = cands[:k]
        if len(cands) > k:
            contested[item["skill_id"]] = cands
            lines = "\n".join(
                f"  {n}. id: {c.course_id} | title: {c.title} | type: "
                f"{'video' if c.course_id.startswith('yt-') else 'course'} | level: {level}"
                for n, c in enumerate(cands, 1))
            blocks.append(f'Skill "{item["skill_name"]}" (skill_id: {item["skill_id"]}; '
                          f'depth {d}/10; objective: {item["objective"]})\n{lines}')
    if not contested:
        return result
    try:
        picks = chat_json(CURATOR_PROMPT.format(k=k, skills_block="\n\n".join(blocks)), CuratorPicks)
    except (LLMUnavailable, ValueError) as e:
        log.warning("Curator LLM failed or returned invalid data: %s", e)
        return result
    for sp in picks.picks:
        cands = contested.get(sp.skill_id)
        if not cands:
            continue
        by_id = {c.course_id: c for c in cands}
        chosen = list(dict.fromkeys(i for i in sp.candidate_ids if i in by_id))[:k]
        if chosen:
            result[sp.skill_id] = [by_id[i] for i in chosen]
    return result
