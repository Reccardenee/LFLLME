from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Literal
import httpx

ModelTier = Literal["cheap", "medium", "large"]
Provider = Literal["ollama", "openai", "anthropic", "openrouter", "mock", "koboldcpp"]


@dataclass
class LLMResponse:
    content: str
    model: str
    provider: Provider
    tokens_in: int = 0
    tokens_out: int = 0
    cached: bool = False
    # Observable provider mode (P0-E)
    requested_provider: Provider | None = None
    actual_provider: Provider | None = None
    fallback_reason: str | None = None
    latency_ms: int | None = None
    error: str | None = None


class LLMProvider(ABC):
    @abstractmethod
    async def generate(
        self, prompt: str, system: str | None = None, model: str | None = None, **kwargs
    ) -> LLMResponse:
        ...

    @abstractmethod
    async def embed(self, text: str, model: str | None = None) -> list[float]:
        ...


class MockProvider(LLMProvider):
    """Deterministic mock for tests and offline dev."""

    async def generate(self, prompt: str, system: str | None = None, model: str | None = None, **kwargs) -> LLMResponse:
        preview = prompt[:80].replace("\n", " ")
        return LLMResponse(
            content=f"[MOCK:{model or 'mock'}] Generated for: {preview}...",
            model=model or "mock",
            provider="mock",
            tokens_in=len(prompt) // 4,
            tokens_out=20,
            requested_provider="mock",
            actual_provider="mock",
            fallback_reason="mock_provider" if kwargs.get("requested") != "mock" else None,
        )

    async def embed(self, text: str, model: str | None = None) -> list[float]:
        # Deterministic fake embedding: hash-based 8-dim vector for tests
        # Real embeddings are 2048d (nemotron) / 768d (nomic); tests use 8-dim mock
        import hashlib

        h = hashlib.md5(text.encode()).hexdigest()
        # Convert hex to 8 floats in [0,1]
        vec = [int(h[i : i + 2], 16) / 255.0 for i in range(0, 16, 2)]
        return vec


class OllamaProvider(LLMProvider):
    """Ollama local provider LFLLME.txt:1013 — cheap/medium/large routing."""

    def __init__(self, base_url: str = "http://localhost:11434", timeout: float = 60.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def generate(
        self, prompt: str, system: str | None = None, model: str | None = None, **kwargs
    ) -> LLMResponse:
        import time

        model = model or "llama3.1:8b"
        payload: dict = {"model": model, "prompt": prompt, "stream": False}
        if system:
            payload["system"] = system
        start = time.time()
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                resp = await client.post(f"{self.base_url}/api/generate", json=payload)
                resp.raise_for_status()
                data = resp.json()
                latency = int((time.time() - start) * 1000)
                return LLMResponse(
                    content=data.get("response", ""),
                    model=model,
                    provider="ollama",
                    tokens_in=data.get("prompt_eval_count", 0),
                    tokens_out=data.get("eval_count", 0),
                    requested_provider="ollama",
                    actual_provider="ollama",
                    latency_ms=latency,
                )
            except Exception as e:
                # Never turn a real-provider failure into fabricated prose. The caller
                # can decide whether to retry, surface an error, or explicitly use mock.
                raise RuntimeError(f"Ollama generation failed for model {model}: {e}") from e

    async def embed(self, text: str, model: str | None = None) -> list[float]:
        model = model or "nomic-embed-text"
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            try:
                resp = await client.post(
                    f"{self.base_url}/api/embeddings", json={"model": model, "prompt": text}
                )
                resp.raise_for_status()
                data = resp.json()
                return data.get("embedding", [])
            except Exception as e:
                raise RuntimeError(f"Ollama embedding failed for model {model}: {e}") from e


class OpenRouterProvider(LLMProvider):
    """OpenRouter provider — unified API for many models, ideal for fast testing."""

    def __init__(self, api_key: str, base_url: str = "https://openrouter.ai/api/v1", timeout: float = 60.0):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def generate(
        self, prompt: str, system: str | None = None, model: str | None = None, **kwargs
    ) -> LLMResponse:
        import asyncio
        import time

        model = model or "openrouter/auto"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/lfllme",
            "X-Title": "LFLLME",
        }
        messages: list[dict] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        payload = {"model": model, "messages": messages, "stream": False}
        for k in ("temperature", "max_tokens", "top_p", "response_format"):
            if k in kwargs:
                payload[k] = kwargs[k]
        start = time.time()
        # Retry transient rate-limit / upstream errors with patient backoff,
        # honoring Retry-After when the provider sends one (free-tier 429s can
        # persist for minutes; analysis/generation run in background tasks).
        import random as _random
        from app.config import settings

        last_error: Exception | None = None
        max_attempts = max(1, int(settings.llm_max_retries) + 1)
        for attempt in range(max_attempts):
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
                    resp.raise_for_status()
                    data = resp.json()
                    choice = data["choices"][0]
                    content = (choice["message"]["content"] if isinstance(choice["message"], dict) else choice.get("text", "")) or ""
                    usage = data.get("usage", {})
                    latency = int((time.time() - start) * 1000)
                    return LLMResponse(
                        content=content,
                        model=data.get("model", model),
                        provider="openrouter",
                        tokens_in=usage.get("prompt_tokens", 0),
                        tokens_out=usage.get("completion_tokens", 0),
                        requested_provider="openrouter",
                        actual_provider="openrouter",
                        latency_ms=latency,
                    )
            except httpx.HTTPStatusError as e:
                last_error = e
                status = e.response.status_code if e.response is not None else 0
                if status not in (408, 425, 429, 500, 502, 503, 504) or attempt == max_attempts - 1:
                    raise
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as e:
                last_error = e
                if attempt == max_attempts - 1:
                    raise
            delay = min(
                float(settings.llm_retry_max_seconds),
                float(settings.llm_retry_base_seconds) * (2 ** attempt),
            )
            try:
                retry_after = (
                    last_error.response.headers.get("retry-after")  # type: ignore[union-attr]
                    if isinstance(last_error, httpx.HTTPStatusError) and last_error.response is not None
                    else None
                )
                if retry_after:
                    delay = min(float(settings.llm_retry_max_seconds), max(delay, float(retry_after)))
            except (TypeError, ValueError):
                pass
            await asyncio.sleep(delay + _random.uniform(0, min(0.5, delay / 4)))
        raise last_error  # pragma: no cover — loop always returns or raises above

    async def embed(self, text: str, model: str | None = None) -> list[float]:
        vectors = await self.embed_many([text], model=model, batch_size=1)
        return vectors[0]

    async def embed_many(self, texts: list[str], model: str | None = None, batch_size: int = 16) -> list[list[float]]:
        import asyncio
        from app.config import settings

        if not texts:
            return []
        default_emb = model or getattr(settings, "openrouter_embedding_model", None) or "nvidia/nemotron-3-embed-1b:free"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/lfllme",
            "X-Title": "LFLLME",
        }
        output: list[list[float]] = []
        for start in range(0, len(texts), max(1, batch_size)):
            batch = texts[start:start + max(1, batch_size)]
            payload = {"model": default_emb, "input": batch, "encoding_format": "float"}
            last_error = None
            attempts = max(1, int(settings.llm_max_retries) + 1)
            for attempt in range(attempts):
                try:
                    async with httpx.AsyncClient(timeout=self.timeout) as client:
                        resp = await client.post(
                            f"{self.base_url}/embeddings", json=payload, headers=headers
                        )
                        resp.raise_for_status()
                        data = resp.json()
                        rows = sorted(
                            data.get("data") or [],
                            key=lambda x: x.get("index", 0),
                        )
                        vectors = [row.get("embedding") for row in rows]
                        if len(vectors) != len(batch) or any(not isinstance(v, list) or not v for v in vectors):
                            raise RuntimeError(
                                f"OpenRouter embedding response contained {len(vectors)} vectors for {len(batch)} inputs"
                            )
                        output.extend(vectors)
                        break
                except httpx.HTTPStatusError as exc:
                    last_error = exc
                    status = exc.response.status_code if exc.response is not None else 0
                    if status not in (408, 425, 429, 500, 502, 503, 504) or attempt == attempts - 1:
                        raise RuntimeError(f"OpenRouter embedding request failed ({status}): {exc}") from exc
                except (httpx.ConnectError, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout) as exc:
                    last_error = exc
                    if attempt == attempts - 1:
                        raise RuntimeError(f"OpenRouter embedding request failed: {exc}") from exc
                delay = min(
                    float(settings.llm_retry_max_seconds),
                    float(settings.llm_retry_base_seconds) * (2 ** attempt),
                )
                try:
                    retry_after = (
                        last_error.response.headers.get("retry-after")
                        if isinstance(last_error, httpx.HTTPStatusError) and last_error.response is not None
                        else None
                    )
                    if retry_after:
                        delay = min(float(settings.llm_retry_max_seconds), max(delay, float(retry_after)))
                except (TypeError, ValueError):
                    pass
                await asyncio.sleep(delay)
        return output

class KoboldCppProvider(LLMProvider):
    """Local chat completions. Embeddings continue to use the configured embedding provider."""

    def __init__(self, base_url: str, model: str, context_limit: int):
        from app.config import local_koboldcpp_url

        self.base_url = local_koboldcpp_url(base_url)
        self.model = model
        self.context_limit = context_limit

    async def generate(self, prompt, system=None, model=None, **kwargs) -> LLMResponse:
        from app.core.compiler.service import estimate_tokens

        output_limit = min(kwargs.get("max_tokens") or 1200, self.context_limit // 4)
        if estimate_tokens(prompt) + estimate_tokens(system or "") + output_limit + 512 > self.context_limit:
            raise RuntimeError("The request exceeds the configured KoboldCpp context window.")
        messages = [{"role": "user", "content": prompt}]
        if system:
            messages.insert(0, {"role": "system", "content": system})
        payload = {
            "model": model or self.model, "messages": messages, "stream": False,
            "max_tokens": output_limit, "temperature": kwargs.get("temperature", 0.2),
        }
        async with httpx.AsyncClient(timeout=120.0, trust_env=False) as client:
            response = await client.post(f"{self.base_url}/v1/chat/completions", json=payload)
            response.raise_for_status()
            data = response.json()
        choice = (data.get("choices") or [{}])[0]
        content = (choice.get("message") or {}).get("content")
        if choice.get("finish_reason") == "length":
            raise RuntimeError("KoboldCpp reached the output limit before completing the response.")
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("KoboldCpp returned an empty completion.")
        usage = data.get("usage") or {}
        return LLMResponse(
            content=content, model=data.get("model") or payload["model"], provider="koboldcpp",
            tokens_in=usage.get("prompt_tokens") or 0, tokens_out=usage.get("completion_tokens") or 0,
            actual_provider="koboldcpp", requested_provider="koboldcpp",
        )

    async def embed(self, text: str, model: str | None = None) -> list[float]:
        raise RuntimeError("KoboldCpp is configured for chat roles only.")


class LLMGateway:
    """
    LLM Gateway LFLLME.txt:1138 with cost-aware routing LFLLME.txt:1013
    Phase 7: role-based capabilities (not just tier names).
    """

    # Tier -> default model mapping — openrouter now uses nemotron per user config
    TIER_MODELS: dict[ModelTier, dict[Provider, str]] = {
        "cheap": {"ollama": "llama3.1:8b", "mock": "mock-cheap", "openai": "gpt-4o-mini", "anthropic": "claude-3-haiku", "openrouter": "nvidia/nemotron-3.5-lightning:free"},
        "medium": {"ollama": "llama3.1:8b", "mock": "mock-medium", "openai": "gpt-4o", "anthropic": "claude-3-sonnet", "openrouter": "nvidia/nemotron-3.5-lightning:free"},
        "large": {"ollama": "qwen2.5:32b", "mock": "mock-large", "openai": "gpt-4o", "anthropic": "claude-3-opus", "openrouter": "nvidia/nemotron-3.5-lightning:free"},
    }

    # Role -> tier + capabilities (Phase 7 — policy-driven selection)
    ROLE_CONFIG: dict[str, dict] = {
        "planner": {"tier": "cheap", "capabilities": ["structured_output"]},
        "writer": {"tier": "large", "capabilities": ["long_context", "prose"]},
        "revision": {"tier": "medium", "capabilities": ["prose", "instruction_following"]},
        "validator": {"tier": "cheap", "capabilities": ["classification", "extraction"]},
        "research": {"tier": "medium", "capabilities": ["search", "prose"]},
        "embeddings": {"tier": "cheap", "capabilities": ["embeddings"], "dimensions": 2048},
    }

    def __init__(
        self,
        default_provider: Provider = "mock",
        ollama_url: str = "http://localhost:11434",
        openrouter_api_key: str | None = None,
        openrouter_base_url: str = "https://openrouter.ai/api/v1",
        ollama_chat_model: str | None = None,
        koboldcpp: KoboldCppProvider | None = None,
        koboldcpp_roles: tuple[str, ...] = (),
    ):
        self.default_provider = default_provider
        self.ollama_chat_model = ollama_chat_model
        self.koboldcpp = koboldcpp
        self.koboldcpp_roles = koboldcpp_roles
        if default_provider not in {"mock", "ollama", "openrouter"}:
            raise ValueError(
                f"Unsupported LLM_DEFAULT_PROVIDER={default_provider!r}; "
                "supported providers are openrouter, ollama, mock."
            )
        self.providers: dict[Provider, LLMProvider] = {
            "mock": MockProvider(),
            "ollama": OllamaProvider(base_url=ollama_url),
        }
        if openrouter_api_key:
            self.providers["openrouter"] = OpenRouterProvider(
                api_key=openrouter_api_key, base_url=openrouter_base_url
            )

    def _resolve_model(self, tier: ModelTier, provider: Provider | None) -> tuple[Provider, str]:
        prov = provider or self.default_provider
        if prov not in self.providers:
            if prov == "openrouter":
                raise RuntimeError(
                    "OpenRouter is selected but OPENROUTER_API_KEY is not configured."
                )
            raise RuntimeError(f"LLM provider '{prov}' is not configured.")
        model = self.ollama_chat_model if prov == "ollama" and self.ollama_chat_model else self.TIER_MODELS[tier].get(prov)
        if not model:
            raise RuntimeError(f"No model configured for tier={tier}, provider={prov}.")
        return prov, model

    def _resolve_role_model(self, role: str, provider: Provider | None) -> tuple[Provider, str] | None:
        """If role-specific override is configured for openrouter, return it."""
        prov = provider or self.default_provider
        if prov != "openrouter":
            return None
        try:
            from app.config import settings as _s

            mapping = {
                "planner": getattr(_s, "openrouter_planner_model", None),
                "writer": getattr(_s, "openrouter_writer_model", None),
                "revision": getattr(_s, "openrouter_revision_model", None),
                "validator": getattr(_s, "openrouter_validator_model", None),
                "research": getattr(_s, "openrouter_research_model", None),
                "embeddings": getattr(_s, "openrouter_embedding_model", None),
            }
            m = mapping.get(role)
            if m:
                return prov, m
        except Exception:
            pass
        return None

    async def generate(
        self,
        prompt: str,
        tier: ModelTier = "medium",
        provider: Provider | None = None,
        system: str | None = None,
        **kwargs,
    ) -> LLMResponse:
        import time

        prov, model = self._resolve_model(tier, provider)
        impl = self.providers.get(prov)
        if impl is None:
            raise RuntimeError(f"LLM provider '{prov}' is not configured.")
        start = time.time()
        resp = await impl.generate(prompt, system=system, model=model, **kwargs)
        # Ensure observable fields
        if resp.requested_provider is None:
            resp.requested_provider = prov
        if resp.actual_provider is None:
            resp.actual_provider = resp.provider
        if resp.latency_ms is None:
            resp.latency_ms = int((time.time() - start) * 1000)
        # Production hard-fail: don't silently mock
        try:
            from app.config import settings as _s

            if getattr(_s, "env", "development") == "production" and resp.actual_provider == "mock" and prov != "mock":
                resp.error = resp.fallback_reason or "mock_fallback_in_production"
                resp.fallback_reason = resp.fallback_reason or "mock_fallback_blocked_in_production"
        except Exception:
            pass
        return resp

    async def embed(self, text: str, provider: Provider | None = None, model: str | None = None) -> list[float]:
        # Respect per-role override for embeddings (nemotron 2048d)
        if model is None:
            override = self._resolve_role_model("embeddings", provider)
            if override is not None:
                _, model = override
        prov = provider or self.default_provider
        impl = self.providers.get(prov)
        if impl is None:
            raise RuntimeError(f"LLM provider '{prov}' is not configured.")
        return await impl.embed(text, model=model)

    async def embed_many(self, texts: list[str], provider: Provider | None = None, model: str | None = None, batch_size: int = 16) -> list[list[float]]:
        """Embed many texts efficiently.

        OpenRouter supports the OpenAI-compatible embeddings endpoint with batched
        inputs. Ollama is handled conservatively through the existing single-text API.
        """
        if not texts:
            return []
        prov = provider or self.default_provider
        if prov == "openrouter":
            impl = self.providers.get("openrouter")
            if not isinstance(impl, OpenRouterProvider):
                raise RuntimeError("OpenRouter is selected but OPENROUTER_API_KEY is not configured.")
            return await impl.embed_many(texts, model=model, batch_size=batch_size)
        # Local providers have no common batch contract; cap concurrency to avoid
        # turning a large import into a request storm.
        import asyncio
        sem = asyncio.Semaphore(4)
        async def one(text: str) -> list[float]:
            async with sem:
                return await self.embed(text, provider=prov, model=model)
        return await asyncio.gather(*(one(t) for t in texts))

    def register(self, name: Provider, provider: LLMProvider):
        self.providers[name] = provider

    async def generate_for_role(self, prompt: str, role: str, provider: Provider | None = None, system: str | None = None, **kwargs) -> LLMResponse:
        """Policy-driven generate: role -> tier mapping with per-role model override."""
        cfg = self.ROLE_CONFIG.get(role, {"tier": "medium"})
        tier: ModelTier = cfg["tier"]  # type: ignore
        if "max_tokens" not in kwargs:
            kwargs["max_tokens"] = {
                "planner": 1200,
                "writer": 4500,
                "revision": 3500,
                "validator": 1200,
                "research": 3000,
            }.get(role, 3000)

        if provider is None and self.uses_koboldcpp(role):
            import time

            if role == "validator":
                kwargs.setdefault("temperature", 0.0)
            start = time.monotonic()
            response = await self.koboldcpp.generate(prompt, system=system, **kwargs)
            response.latency_ms = int((time.monotonic() - start) * 1000)
            return response

        override = self._resolve_role_model(role, provider)
        if override is not None:
            prov, model = override
            impl = self.providers.get(prov)
            if impl is None:
                raise RuntimeError(f"LLM provider '{prov}' is not configured.")
            import time
            start = time.time()
            resp = await impl.generate(prompt, system=system, model=model, **kwargs)
            if resp.requested_provider is None:
                resp.requested_provider = prov
            if resp.actual_provider is None:
                resp.actual_provider = resp.provider
            if resp.latency_ms is None:
                resp.latency_ms = int((time.time() - start) * 1000)
            return resp

        return await self.generate(prompt, tier=tier, provider=provider, system=system, **kwargs)

    def uses_koboldcpp(self, role: str) -> bool:
        return self.koboldcpp is not None and role in self.koboldcpp_roles

    def get_role_tier(self, role: str) -> ModelTier:
        return self.ROLE_CONFIG.get(role, {"tier": "medium"})["tier"]  # type: ignore
