"""Resource Curator: deterministic pick from the course catalog (no LLM call, no live API).

YouTube playlists are catalog entries too, fetched by the weekly refresh (core/catalog_refresh.py)."""
from typing import TypedDict

from ..core.vectorstore import courses_collection, with_fresh
from ..schemas import PathResource


class CurateItem(TypedDict):
    skill_id: str
    skill_name: str
    depth_score: int
    objective: str


def _candidates(item: CurateItem) -> list[tuple[PathResource, str]]:
    hits = with_fresh(courses_collection, lambda c: c.get(where={"skill_id": item["skill_id"]}))
    if not hits or not hits["ids"]:
        return []
    return [(PathResource(course_id=cid, title=meta["title"], provider=meta["provider"],
                          url=meta["url"], free=bool(meta.get("free", True))), meta.get("level") or "")
            for cid, meta in zip(hits["ids"], hits["metadatas"])]


def curate_resources_batch(items: list[CurateItem], k: int = 2) -> dict[str, list[PathResource]]:
    """Per skill: the first k catalog entries, level-matched first, then catalog order.
    Level is the entry's own level; with none, a level word in the title counts."""
    result: dict[str, list[PathResource]] = {}
    for item in items:
        d = item["depth_score"]
        level = "beginner" if d < 4 else "intermediate" if d < 8 else "advanced"
        matches = lambda c: c[1] == level if c[1] else level in c[0].title.lower()
        result[item["skill_id"]] = [r for r, _ in sorted(_candidates(item), key=lambda c: not matches(c))][:k]
    return result
