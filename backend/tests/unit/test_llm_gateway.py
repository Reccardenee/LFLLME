"""
Tests for LLM Gateway: routing, tiers, mock fallback
Refs: LFLLME.txt:1013, 1138, 1032
"""

import pytest
from app.core.llm.gateway import LLMGateway, MockProvider, OllamaProvider


@pytest.mark.asyncio
async def test_mock_provider_generate():
    mock = MockProvider()
    resp = await mock.generate("Hello world, write a scene", model="mock-large")
    assert "MOCK" in resp.content
    assert "Hello world" in resp.content
    assert resp.model == "mock-large"
    assert resp.provider == "mock"
    assert resp.tokens_in > 0


@pytest.mark.asyncio
async def test_mock_provider_embed_deterministic():
    mock = MockProvider()
    v1 = await mock.embed("Marco distrusts Maria")
    v2 = await mock.embed("Marco distrusts Maria")
    v3 = await mock.embed("Elena died")
    assert v1 == v2  # deterministic
    assert v1 != v3
    assert len(v1) == 8
    assert all(0 <= x <= 1 for x in v1)


@pytest.mark.asyncio
async def test_gateway_tier_routing():
    gw = LLMGateway(default_provider="mock")
    # cheap/medium/large should resolve to different models
    cheap = await gw.generate("test", tier="cheap")
    medium = await gw.generate("test", tier="medium")
    large = await gw.generate("test", tier="large")

    assert cheap.model == "mock-cheap"
    assert medium.model == "mock-medium"
    assert large.model == "mock-large"


@pytest.mark.asyncio
async def test_gateway_default_provider_mock():
    gw = LLMGateway(default_provider="mock")
    resp = await gw.generate("Write a chapter", tier="large")
    assert resp.provider == "mock"
    assert "MOCK" in resp.content


@pytest.mark.asyncio
async def test_gateway_explicit_provider_failure_is_not_mocked():
    gw = LLMGateway(default_provider="mock")
    with pytest.raises(RuntimeError, match="Ollama generation failed"):
        await gw.generate("test fallback", tier="cheap", provider="ollama")


@pytest.mark.asyncio
async def test_gateway_embed():
    gw = LLMGateway(default_provider="mock")
    vec = await gw.embed("Test embedding")
    assert isinstance(vec, list)
    assert len(vec) == 8
    # Deterministic
    vec2 = await gw.embed("Test embedding")
    assert vec == vec2


@pytest.mark.asyncio
async def test_gateway_register_custom_provider():
    gw = LLMGateway(default_provider="mock")

    class CustomMock(MockProvider):
        async def generate(self, prompt, system=None, model=None, **kwargs):
            from app.core.llm.gateway import LLMResponse

            return LLMResponse(content="CUSTOM", model="custom", provider="mock")

    gw.register("mock", CustomMock())
    resp = await gw.generate("anything")
    assert resp.content == "CUSTOM"


def test_gateway_tier_models_defined():
    gw = LLMGateway()
    assert "cheap" in gw.TIER_MODELS
    assert "medium" in gw.TIER_MODELS
    assert "large" in gw.TIER_MODELS
    for tier in ["cheap", "medium", "large"]:
        assert "mock" in gw.TIER_MODELS[tier]
        assert "ollama" in gw.TIER_MODELS[tier]


@pytest.mark.asyncio
async def test_ollama_failure_is_explicit():
    ollama = OllamaProvider(base_url="http://localhost:19999", timeout=1.0)
    with pytest.raises(RuntimeError, match="Ollama generation failed"):
        await ollama.generate("Hello", model="llama3.1:8b")
    with pytest.raises(RuntimeError, match="Ollama embedding failed"):
        await ollama.embed("test")


@pytest.mark.asyncio
async def test_openrouter_gives_up_after_configured_retries(monkeypatch):
    import asyncio
    import httpx
    from app.core.llm.gateway import OpenRouterProvider

    calls = {"n": 0, "slept": 0.0}

    class FakeResp:
        status_code = 429
        headers = {}

        def raise_for_status(self):
            raise httpx.HTTPStatusError("429", request=None, response=self)  # type: ignore[arg-type]

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **k):
            calls["n"] += 1
            return FakeResp()

    async def fake_sleep(delay):
        calls["slept"] += delay

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    provider = OpenRouterProvider(api_key="test-key")
    with pytest.raises(httpx.HTTPStatusError):
        await provider.generate("hi", model="m")
    assert calls["n"] == 3
    assert calls["slept"] > 0


@pytest.mark.asyncio
async def test_openrouter_retries_429_then_succeeds(monkeypatch):
    import asyncio
    import httpx
    from app.core.llm.gateway import OpenRouterProvider

    async def fake_sleep(delay):
        return None

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    calls = {"n": 0}

    class FakeResp:
        def __init__(self, status, headers=None):
            self.status_code = status
            self.headers = headers or {}

        def raise_for_status(self):
            if self.status_code == 429:
                raise httpx.HTTPStatusError("429", request=None, response=self)  # type: ignore[arg-type]

        def json(self):
            return {"choices": [{"message": {"content": "hello"}}], "model": "m", "usage": {}}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, *a, **k):
            calls["n"] += 1
            if calls["n"] == 1:
                return FakeResp(429, {"retry-after": "0"})
            return FakeResp(200)

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    provider = OpenRouterProvider(api_key="test-key")
    resp = await provider.generate("hi", model="m")
    assert resp.content == "hello"
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_openrouter_embedding_batch(monkeypatch):
    import httpx
    from app.core.llm.gateway import OpenRouterProvider
    calls = {"n": 0, "inputs": []}

    class Resp:
        def raise_for_status(self): pass
        def json(self):
            return {"data": [
                {"index": 1, "embedding": [0.2, 0.3]},
                {"index": 0, "embedding": [0.1, 0.2]},
            ]}

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def post(self, url, json=None, **kwargs):
            calls["n"] += 1
            calls["inputs"].append(json["input"])
            return Resp()

    monkeypatch.setattr(httpx, "AsyncClient", Client)
    p = OpenRouterProvider(api_key="test-key")
    vectors = await p.embed_many(["a", "b"], batch_size=16)
    assert calls["n"] == 1
    assert calls["inputs"] == [["a", "b"]]
    assert vectors == [[0.1, 0.2], [0.2, 0.3]]
