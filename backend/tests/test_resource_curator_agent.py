"""Resource Curator Agent: mocked-LLM tests mirroring test_quiz_agent.py's
pattern — retrieval is mocked (courses_collection, search_youtube_videos) so
these run offline with no real Chroma/YouTube calls."""
from unittest.mock import patch

from app.agents.resource_curator_agent import curate_resources_batch
from app.core.llm import LLMUnavailable
from app.llm_schemas import CuratorPicks, SkillPicks
from app.schemas import PathResource


def _catalog_hits(n):
    return {
        "ids": [f"course-{i}" for i in range(n)],
        "metadatas": [
            {"title": f"Course {i}", "provider": "Udemy", "url": f"https://ex.com/{i}", "free": True}
            for i in range(n)
        ],
    }


def _no_courses():
    return {"ids": [], "metadatas": []}


def _item(sid="python"):
    return {"skill_id": sid, "skill_name": sid.title(), "depth_score": 5, "objective": "Learn basics"}


def _run(items, picks=None, n=4, exc=None):
    """Run the batch with per-skill catalog hits ids '<sid>-i'; returns (result, chat_json mock)."""
    def get(where):
        sid = where["skill_id"]
        return {"ids": [f"{sid}-{i}" for i in range(n)],
                "metadatas": [{"title": f"{sid} {i}", "provider": "Udemy",
                               "url": f"https://ex.com/{sid}/{i}", "free": True} for i in range(n)]}
    with patch("app.agents.resource_curator_agent.search_youtube_videos", return_value=[]), \
         patch("app.agents.resource_curator_agent.with_fresh", side_effect=lambda _c, fn: fn(type("C", (), {"get": staticmethod(lambda where: get(where))}))), \
         patch("app.agents.resource_curator_agent.chat_json") as cj:
        if exc:
            cj.side_effect = exc
        else:
            cj.return_value = picks
        return curate_resources_batch(items, k=2), cj


def _ids(res, sid):
    return [r.course_id for r in res[sid]]


def test_valid_picks_pass_through():
    res, _ = _run([_item()], CuratorPicks(picks=[SkillPicks(skill_id="python", candidate_ids=["python-1", "python-2"])]))
    assert set(_ids(res, "python")) == {"python-1", "python-2"}


def test_invented_candidate_id_is_dropped():
    res, _ = _run([_item()], CuratorPicks(picks=[SkillPicks(skill_id="python", candidate_ids=["python-1", "bogus"])]))
    assert _ids(res, "python") == ["python-1"]


def test_all_invalid_picks_trigger_deterministic_fallback():
    res, _ = _run([_item()], CuratorPicks(picks=[SkillPicks(skill_id="python", candidate_ids=["b1", "b2"])]))
    assert _ids(res, "python") == ["python-0", "python-1"]


def test_duplicate_picks_are_deduped():
    res, _ = _run([_item()], CuratorPicks(picks=[SkillPicks(skill_id="python", candidate_ids=["python-1", "python-1", "python-2"])]))
    assert _ids(res, "python") == ["python-1", "python-2"]


def test_mock_youtube_results_never_enter_candidate_pool():
    mock_yt = [PathResource(course_id="yt-mock-0", title="Sample", provider="YouTube (Fallback)",
                            url="https://www.youtube.com/watch?v=x", free=True)]
    with patch("app.agents.resource_curator_agent.search_youtube_videos", return_value=mock_yt), \
         patch("app.agents.resource_curator_agent.with_fresh", return_value={"ids": [], "metadatas": []}):
        res = curate_resources_batch([_item()], k=2)
    assert res["python"] == []


def test_one_llm_call_for_many_steps():
    items = [_item(f"s{i}") for i in range(5)]
    _, cj = _run(items, CuratorPicks(picks=[]))
    assert cj.call_count == 1
    prompt = cj.call_args.args[0]
    assert all(f"s{i}-0" in prompt for i in range(5))


def test_skips_llm_when_all_have_k_or_fewer():
    res, cj = _run([_item("a"), _item("b")], n=2)
    assert cj.call_count == 0
    assert _ids(res, "a") == ["a-0", "a-1"]


def test_unknown_ids_fall_back_per_skill():
    picks = CuratorPicks(picks=[SkillPicks(skill_id="a", candidate_ids=["x", "y"]),
                                SkillPicks(skill_id="b", candidate_ids=["b-3", "b-2"])])
    res, _ = _run([_item("a"), _item("b")], picks)
    assert _ids(res, "a") == ["a-0", "a-1"]
    assert _ids(res, "b") == ["b-3", "b-2"]


def test_llm_unavailable_falls_back_to_first_k():
    res, _ = _run([_item()], exc=LLMUnavailable("down"))
    assert _ids(res, "python") == ["python-0", "python-1"]


def test_value_error_falls_back_to_first_k():
    res, _ = _run([_item()], exc=ValueError("bad json"))
    assert _ids(res, "python") == ["python-0", "python-1"]
