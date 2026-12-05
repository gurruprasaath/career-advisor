"""Resource Curator: deterministic pick from retrieved candidates (no LLM call)."""
from typing import TypedDict

from ..core.vectorstore import courses_collection, with_fresh
from ..providers.youtube import search_youtube_videos
from ..schemas import PathResource


class CurateItem(TypedDict):
    skill_id: str
    skill_name: str
    depth_score: int
    objective: str


def _candidates(item: CurateItem, level: str) -> list[PathResource]:
    pool: dict[str, PathResource] = {}
    # Mock YouTube results (course_id "yt-mock-", returned with no API key) must
    # never enter the pool: they'd be returned as "curated" resources.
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
    """Per skill: the first k candidates, level-matched titles first, then retrieval
    order (real YouTube results, then catalog courses)."""
    result: dict[str, list[PathResource]] = {}
    for item in items:
        d = item["depth_score"]
        level = "beginner" if d < 4 else "intermediate" if d < 8 else "advanced"
        cands = _candidates(item, level)
        # ponytail: level match is a title keyword test; catalog courses carry no level field
        result[item["skill_id"]] = sorted(cands, key=lambda c: level not in c.title.lower())[:k]
    return result
