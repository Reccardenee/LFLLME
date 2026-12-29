"""
Tavily provider failure-path tests: timeout, malformed, rate-limit, fallback.
"""

import pytest
import httpx
from fastapi import HTTPException
from unittest.mock import AsyncMock, MagicMock, patch

from app.core.research.providers.tavily import TavilyProvider
from app.core.research.providers.mock_provider import MockSearchProvider
from app.core.agents.research import ResearchAgent


@pytest.mark.asyncio
async def test_tavily_timeout_is_not_converted_to_synthetic():
    provider = TavilyProvider(api_key="test-key", base_url="https://api.tavily.com", timeout=5)
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(side_effect=httpx.TimeoutException("timeout", request=MagicMock()))
    mock_cm = AsyncMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=None)
    with patch("httpx.AsyncClient", return_value=mock_cm):
        with pytest.raises(httpx.TimeoutException):
            await provider.search("test query", top_k=2)

    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    from sqlalchemy.orm import sessionmaker
    from app.db.session import Base
    import app.models
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    from app.models.project import Project
    proj = Project(name="TavilyTimeout")
    db.add(proj); db.commit(); db.refresh(proj)
    failing_provider = TavilyProvider(api_key="key")
    async def fake_search(*args, **kwargs):
        raise httpx.TimeoutException("timeout", request=MagicMock())
    failing_provider.search = fake_search
    agent = ResearchAgent(db=db, search_provider=failing_provider)
    with pytest.raises(HTTPException) as exc:
        await agent.research(project_id=proj.id, query="Elena motive", top_k=2)
    assert exc.value.status_code == 502
    db.close(); engine.dispose()


@pytest.mark.asyncio
async def test_tavily_429_rate_limit():
    provider = TavilyProvider(api_key="key")
    mock_resp = MagicMock()
    mock_resp.raise_for_status.side_effect = httpx.HTTPStatusError("429 Too Many Requests", request=MagicMock(), response=MagicMock(status_code=429))
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_cm = AsyncMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=None)
    with patch("httpx.AsyncClient", return_value=mock_cm):
        with pytest.raises(httpx.HTTPStatusError):
            await provider.search("rate limit query", top_k=2)


@pytest.mark.asyncio
async def test_tavily_malformed_json():
    provider = TavilyProvider(api_key="key")
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.side_effect = ValueError("malformed json")
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_cm = AsyncMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=None)
    with patch("httpx.AsyncClient", return_value=mock_cm):
        with pytest.raises(ValueError):
            await provider.search("bad json", top_k=2)


@pytest.mark.asyncio
async def test_tavily_missing_fields_and_score_string():
    """Missing title/url/content, score as string, should not throw."""
    provider = TavilyProvider(api_key="key")
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = {
        "results": [
            {"title": None, "url": None, "content": None, "score": "invalid", "published_date": None},
            {"title": "Good Title", "url": "https://example.com/a", "content": "Some content here", "score": 0.9},
        ],
        "answer": ""
    }
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_cm = AsyncMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=None)
    with patch("httpx.AsyncClient", return_value=mock_cm):
        findings = await provider.search("missing fields", top_k=2)
    assert len(findings) == 2
    # First fallback to title-derived
    assert findings[0]["claim"] == "Tavily result 1"
    assert findings[0]["confidence"] == 0.65  # invalid score fallback
    assert findings[1]["claim"] == "Good Title"
    assert findings[1]["confidence"] == 0.9


@pytest.mark.asyncio
async def test_tavily_content_truncation_and_published_alias():
    provider = TavilyProvider(api_key="key")
    long_content = "a" * 600
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = {
        "results": [
            {"title": "Long", "url": "https://example.com/long", "content": long_content, "score": 0.8, "publishedDate": "2024-05-01T00:00:00Z"},
        ]
    }
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_cm = AsyncMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=None)
    with patch("httpx.AsyncClient", return_value=mock_cm):
        findings = await provider.search("long query", top_k=1)
    assert len(findings[0]["evidence"]) == 501  # 500 + …
    assert findings[0]["evidence"].endswith("…")
    assert findings[0]["published_at"] == "2024-05-01T00:00:00Z"
    assert len(findings[0]["evidence_span"]) <= 121


@pytest.mark.asyncio
async def test_tavily_answer_fallback_when_no_results():
    provider = TavilyProvider(api_key="key")
    mock_resp = MagicMock()
    mock_resp.raise_for_status = MagicMock()
    mock_resp.json.return_value = {"results": [], "answer": "This is the answer from Tavily synthesis."}
    mock_client = AsyncMock()
    mock_client.post = AsyncMock(return_value=mock_resp)
    mock_cm = AsyncMock()
    mock_cm.__aenter__ = AsyncMock(return_value=mock_client)
    mock_cm.__aexit__ = AsyncMock(return_value=None)
    with patch("httpx.AsyncClient", return_value=mock_cm):
        findings = await provider.search("empty results", top_k=2)
    assert len(findings) == 1
    assert "answer" in findings[0]["source"]
    assert findings[0]["evidence"] == "This is the answer from Tavily synthesis."


@pytest.mark.asyncio
async def test_research_agent_provider_failure_is_explicit(db_session):
    from app.models.project import Project
    proj = Project(name="FailedResearch")
    db_session.add(proj); db_session.commit(); db_session.refresh(proj)

    class FailingProvider:
        async def search(self, query, top_k=3):
            raise httpx.HTTPStatusError("429", request=MagicMock(), response=MagicMock(status_code=429))

    agent = ResearchAgent(db=db_session, search_provider=FailingProvider())
    with pytest.raises(HTTPException) as exc:
        await agent.research(project_id=proj.id, query="fallback test", top_k=2)
    assert exc.value.status_code == 502
    from app.models.fact import Fact
    from app.models.memory import MemoryChunk
    assert db_session.query(Fact).filter(Fact.project_id == proj.id).count() == 0
    assert db_session.query(MemoryChunk).filter(MemoryChunk.project_id == proj.id).count() == 0


def test_tavily_provider_base_url_strip():
    p = TavilyProvider(api_key="k", base_url="https://api.tavily.com/")
    assert p.base_url == "https://api.tavily.com"
