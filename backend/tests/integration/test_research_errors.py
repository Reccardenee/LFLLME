"""Integration tests for explicit research-provider behavior."""

import httpx
from unittest.mock import MagicMock


def test_research_api_tavily_timeout_is_502(client, monkeypatch):
    proj = client.post("/projects", json={"name": "ResearchTimeoutAPI"}).json()
    pid = proj["id"]
    async def fake_search(self, query, top_k=3):
        raise httpx.TimeoutException("timeout", request=MagicMock())
    monkeypatch.setattr("app.core.research.providers.tavily.TavilyProvider.search", fake_search)
    monkeypatch.setattr("app.config.settings.tavily_api_key", "fake-key", raising=False)
    monkeypatch.setattr("app.config.settings.research_provider", "tavily", raising=False)
    r = client.post("/research", json={"project_id": pid, "query": "timeout", "top_k": 2})
    assert r.status_code == 502


def test_research_api_tavily_429_is_502(client, monkeypatch):
    proj = client.post("/projects", json={"name": "Research429"}).json()
    pid = proj["id"]
    async def fake_search(self, query, top_k=3):
        raise httpx.HTTPStatusError("429", request=MagicMock(), response=MagicMock(status_code=429))
    monkeypatch.setattr("app.core.research.providers.tavily.TavilyProvider.search", fake_search)
    monkeypatch.setattr("app.config.settings.tavily_api_key", "fake-key", raising=False)
    monkeypatch.setattr("app.config.settings.research_provider", "tavily", raising=False)
    r = client.post("/research", json={"project_id": pid, "query": "rate limited", "top_k": 1})
    assert r.status_code == 502


def test_research_api_malformed_response_is_502(client, monkeypatch):
    proj = client.post("/projects", json={"name": "ResearchMalformed"}).json()
    pid = proj["id"]
    async def fake_search(self, query, top_k=3):
        raise ValueError("malformed json from tavily")
    monkeypatch.setattr("app.core.research.providers.tavily.TavilyProvider.search", fake_search)
    monkeypatch.setattr("app.config.settings.tavily_api_key", "fake-key", raising=False)
    monkeypatch.setattr("app.config.settings.research_provider", "tavily", raising=False)
    r = client.post("/research", json={"project_id": pid, "query": "bad json", "top_k": 2})
    assert r.status_code == 502


def test_research_api_requires_explicit_mock_when_no_key(client, monkeypatch):
    monkeypatch.setattr("app.config.settings.tavily_api_key", None, raising=False)
    monkeypatch.setattr("app.config.settings.research_provider", "tavily", raising=False)
    proj = client.post("/projects", json={"name": "ResearchNoKey"}).json()
    pid = proj["id"]
    r = client.post("/research", json={"project_id": pid, "query": "no key", "top_k": 2})
    assert r.status_code == 503

    monkeypatch.setattr("app.config.settings.research_provider", "mock", raising=False)
    r = client.post("/research", json={"project_id": pid, "query": "explicit mock", "top_k": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] == 2
    assert all(f["source"].startswith("synthetic:") for f in body["findings"])
