"""Resource Curator: deterministic, no LLM. Retrieval is mocked
(courses_collection, search_youtube_videos) so these run offline."""
from unittest.mock import patch

import app.agents.resource_curator_agent as curator
from app.agents.resource_curator_agent import curate_resources_batch
from app.schemas import PathResource


def _item(sid="python", depth=5):
    return {"skill_id": sid, "skill_name": sid.title(), "depth_score": depth, "objective": "Learn basics"}


def _run(items, titles=None, yt=()):
    """Catalog hits '<sid>-i' with the given titles (default '<sid> i')."""
    def get(where):
        sid = where["skill_id"]
        ts = titles or [f"{sid} {i}" for i in range(4)]
        return {"ids": [f"{sid}-{i}" for i in range(len(ts))],
                "metadatas": [{"title": t, "provider": "Udemy", "url": f"https://ex.com/{sid}/{i}",
                               "free": True} for i, t in enumerate(ts)]}
    coll = type("C", (), {"get": staticmethod(lambda where: get(where))})
    with patch.object(curator, "search_youtube_videos", return_value=list(yt)), \
         patch.object(curator, "with_fresh", side_effect=lambda _c, fn: fn(coll)):
        return curate_resources_batch(items, k=2)


def _ids(res, sid):
    return [r.course_id for r in res[sid]]


def _yt(cid, title="Video"):
    return PathResource(course_id=cid, title=title, provider="YouTube",
                        url=f"https://www.youtube.com/watch?v={cid}", free=True)


def test_curator_never_calls_the_llm():
    assert not hasattr(curator, "chat_json") and not hasattr(curator, "CURATOR_PROMPT")


def test_first_k_in_retrieval_order_when_no_level_match():
    res = _run([_item("a"), _item("b")])
    assert _ids(res, "a") == ["a-0", "a-1"] and _ids(res, "b") == ["b-0", "b-1"]


def test_level_match_comes_first_then_retrieval_order():
    titles = ["Python Basics", "Advanced Python", "Intermediate Python", "Python intermediate tips"]
    assert _ids(_run([_item(depth=5)], titles), "python") == ["python-2", "python-3"]
    assert _ids(_run([_item(depth=9)], titles), "python") == ["python-1", "python-0"]
    assert _ids(_run([_item(depth=1)], titles), "python") == ["python-0", "python-1"]


def test_real_youtube_results_come_before_catalog_courses():
    res = _run([_item()], yt=[_yt("vid1")])
    assert _ids(res, "python") == ["vid1", "python-0"]


def test_deterministic_across_calls():
    titles = ["X", "Intermediate X", "Y", "Intermediate Y"]
    assert _ids(_run([_item()], titles), "python") == _ids(_run([_item()], titles), "python")


def test_mock_youtube_results_never_enter_candidate_pool():
    mock_yt = [PathResource(course_id="yt-mock-0", title="Sample", provider="YouTube (Fallback)",
                            url="https://www.youtube.com/watch?v=x", free=True)]
    with patch.object(curator, "search_youtube_videos", return_value=mock_yt), \
         patch.object(curator, "with_fresh", return_value={"ids": [], "metadatas": []}):
        res = curate_resources_batch([_item()], k=2)
    assert res["python"] == []
