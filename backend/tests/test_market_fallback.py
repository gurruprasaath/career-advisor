from app.agents import market_agent
from app.providers.base import JobProvider


class _Dead(JobProvider):
    def fetch(self, role, limit=50):
        return []

    def available_roles(self):
        return []


def test_empty_live_source_falls_back_to_sample(monkeypatch):
    monkeypatch.setattr(market_agent, "get_job_provider", lambda: _Dead())
    demand, _, notes = market_agent.analyse_market("Full-Stack Developer")
    assert demand.skills
    assert any("bundled sample" in n for n in notes)
