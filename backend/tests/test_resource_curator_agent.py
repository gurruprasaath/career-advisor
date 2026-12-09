"""Resource Curator: deterministic, no LLM, no live API. The catalog collection is mocked."""
from unittest.mock import patch

import app.agents.resource_curator_agent as curator
from app.agents.resource_curator_agent import curate_resources_batch


def _item(sid="python", depth=5):
    return {"skill_id": sid, "skill_name": sid.title(), "depth_score": depth, "objective": "Learn basics"}


def _run(items, titles=None, levels=None):
    """Catalog hits '<sid>-i' with the given titles (default '<sid> i') and levels (default '')."""
    def get(where):
        sid = where["skill_id"]
        ts = titles or [f"{sid} {i}" for i in range(4)]
        lv = levels or [""] * len(ts)
        return {"ids": [f"{sid}-{i}" for i in range(len(ts))],
                "metadatas": [{"title": t, "provider": "P", "url": f"https://ex.com/{sid}/{i}",
                               "free": True, "level": lv[i]} for i, t in enumerate(ts)]}
    coll = type("C", (), {"get": staticmethod(lambda where: get(where))})
    with patch.object(curator, "with_fresh", side_effect=lambda _c, fn: fn(coll)):
        return curate_resources_batch(items, k=2)


def _ids(res, sid):
    return [r.course_id for r in res[sid]]


def test_curator_never_calls_the_llm_or_youtube():
    assert not hasattr(curator, "chat_json") and not hasattr(curator, "search_youtube_videos")


def test_first_k_in_catalog_order_when_no_level_match():
    res = _run([_item("a"), _item("b")])
    assert _ids(res, "a") == ["a-0", "a-1"] and _ids(res, "b") == ["b-0", "b-1"]


def test_title_level_match_when_entries_have_no_level():
    titles = ["Python Basics", "Advanced Python", "Intermediate Python", "Python intermediate tips"]
    assert _ids(_run([_item(depth=5)], titles), "python") == ["python-2", "python-3"]
    assert _ids(_run([_item(depth=9)], titles), "python") == ["python-1", "python-0"]


def test_entry_level_beats_title_words():
    titles = ["Advanced Python", "Python advanced tips", "Python B"]
    levels = ["beginner", "", "intermediate"]
    # entry 0 says beginner in its level field, so its "Advanced" title doesn't make it advanced;
    # entry 1 has no level, so its title decides
    assert _ids(_run([_item(depth=9)], titles, levels), "python") == ["python-1", "python-0"]
    assert _ids(_run([_item(depth=5)], titles, levels), "python") == ["python-2", "python-0"]


def test_empty_catalog_gives_no_resources():
    with patch.object(curator, "with_fresh", return_value={"ids": [], "metadatas": []}):
        assert curate_resources_batch([_item()], k=2)["python"] == []
