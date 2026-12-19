import json

import pytest

from app.providers.snapshot import SnapshotJobProvider


def _write(d, role, n=12, fetched="2026-10-08 22:20:33", text="x"):
    postings = [{"id": f"{role}-{i}", "role": role, "title": "t", "company": "c", "location": "l",
                 "description": text, "skills": [], "url": f"http://e/{i}"} for i in range(n)]
    (d / f"{role.lower().replace(' ', '-')}.json").write_text(json.dumps({
        "role": role, "fetched_at": fetched, "n_postings": n, "postings": postings}), encoding="utf-8")


def test_roles_from_files(tmp_path):
    _write(tmp_path, "Data Scientist")
    _write(tmp_path, "Data Engineer")
    assert SnapshotJobProvider(tmp_path).available_roles() == ["Data Engineer", "Data Scientist"]


def test_rejects_short_file(tmp_path):
    _write(tmp_path, "Data Scientist", n=3)
    with pytest.raises(ValueError, match="data-scientist.json"):
        SnapshotJobProvider(tmp_path)


def test_fetch_and_as_of(tmp_path):
    _write(tmp_path, "Data Scientist")
    p = SnapshotJobProvider(tmp_path)
    got = p.fetch("data scientist", limit=5)
    assert len(got) == 5 and got[0]["url"]
    assert p.fetch("Nope") == []
    assert p.as_of("Data Scientist") == "2026-10-08"


def test_snapshot_id_changes_with_content(tmp_path):
    _write(tmp_path, "Data Scientist")
    a = SnapshotJobProvider(tmp_path).snapshot_id
    assert a == SnapshotJobProvider(tmp_path).snapshot_id and len(a) == 12
    _write(tmp_path, "Data Scientist", text="y")
    assert SnapshotJobProvider(tmp_path).snapshot_id != a


def test_market_profile_carries_source_and_date(monkeypatch, tmp_path):
    from app.agents import market_agent
    _write(tmp_path, "Data Scientist", text="Python and SQL")
    monkeypatch.setattr(market_agent, "get_job_provider", lambda: SnapshotJobProvider(tmp_path))
    demand, _, _ = market_agent.analyse_market("Data Scientist")
    assert demand.source == "snapshot"
    assert demand.as_of == "2026-10-08"
