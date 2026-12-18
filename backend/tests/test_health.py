"""Health endpoint (no Chroma, no 500s) and version hashes."""
import pytest
from fastapi.testclient import TestClient

from app import main
from app.core import versions
from app.main import app

OK = {"reachable": True, "model_present": True, "loaded": True}


@pytest.fixture
def client():
    app.state.collection_counts = {}
    return TestClient(app)


def test_health_ok_when_ollama_and_db_ok(client, monkeypatch):
    monkeypatch.setattr(main, "ollama_status", lambda: OK)
    body = client.get("/api/health").json()
    assert body["status"] == "ok" and body["db"] is True
    assert body["prompt_version"] == versions.prompt_version()
    assert body["taxonomy_version"] == versions.taxonomy_version()
    assert set(body["snapshot"]) == {"id", "roles", "as_of"}


def test_health_degraded_when_ollama_down(client, monkeypatch):
    monkeypatch.setattr(main, "ollama_status", lambda: {**OK, "reachable": False})
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "degraded"


def test_health_never_touches_chroma(client, monkeypatch):
    def boom():
        raise AssertionError("warm_up called")
    monkeypatch.setattr("app.core.vectorstore.warm_up", boom)
    monkeypatch.setattr(main, "warm_up", boom)
    monkeypatch.setattr(main, "ollama_status", lambda: OK)
    assert client.get("/api/health").status_code == 200


def test_health_survives_provider_failure(client, monkeypatch):
    def boom():
        raise RuntimeError("no provider")
    monkeypatch.setattr(versions, "get_job_provider", boom)
    monkeypatch.setattr(main, "ollama_status", lambda: OK)
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["snapshot"] == {"id": None, "roles": [], "as_of": {}}


def test_prompt_version_changes_when_a_prompt_changes(monkeypatch):
    from app.agents import quiz_agent
    before = versions.prompt_version()
    assert len(before) == 12
    versions.prompt_version.cache_clear()
    monkeypatch.setattr(quiz_agent, "QUIZ_PROMPT", quiz_agent.QUIZ_PROMPT + " changed")
    try:
        assert versions.prompt_version() != before
    finally:
        monkeypatch.undo()
        versions.prompt_version.cache_clear()
    assert versions.prompt_version() == before


def test_rules_version_changes_the_prompt_hash(monkeypatch):
    from app.agents import verifier_agent
    before = versions.prompt_version()
    versions.prompt_version.cache_clear()
    monkeypatch.setattr(verifier_agent, "RULES_VERSION", verifier_agent.RULES_VERSION + "-bumped")
    try:
        assert versions.prompt_version() != before
    finally:
        monkeypatch.undo()
        versions.prompt_version.cache_clear()
    assert versions.prompt_version() == before
