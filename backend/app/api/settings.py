import logging
from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from app.config import local_koboldcpp_url, normalize_koboldcpp_roles, settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["settings"])


class SettingsUpdate(BaseModel):
    llm_default_provider: Optional[str] = None
    openrouter_api_key: Optional[str] = None
    openrouter_base_url: Optional[str] = None
    ollama_base_url: Optional[str] = None
    ollama_chat_model: Optional[str] = None
    koboldcpp_base_url: str | None = None
    koboldcpp_model: str | None = Field(default=None, min_length=1, max_length=150)
    koboldcpp_context_limit: int | None = Field(default=None, ge=4096, le=32768)
    koboldcpp_roles: str | None = None
    research_provider: Optional[str] = None
    tavily_api_key: Optional[str] = None

    @field_validator("koboldcpp_base_url")
    @classmethod
    def validate_koboldcpp_url(cls, value: str | None) -> str | None:
        return local_koboldcpp_url(value) if value is not None else None

    @field_validator("koboldcpp_roles")
    @classmethod
    def validate_koboldcpp_roles(cls, value: str | None) -> str | None:
        return normalize_koboldcpp_roles(value) if value is not None else None


@router.get("")
def get_settings():
    return {
        "llm_default_provider": settings.llm_default_provider,
        "openrouter_configured": bool(settings.openrouter_api_key and not settings.openrouter_api_key.startswith("sk-or-v1-ROTATED_PLACEHOLDER")),
        "openrouter_base_url": settings.openrouter_base_url,
        "openrouter_cheap_model": settings.openrouter_cheap_model,
        "openrouter_medium_model": settings.openrouter_medium_model,
        "openrouter_large_model": settings.openrouter_large_model,
        "ollama_base_url": settings.ollama_base_url,
        "ollama_chat_model": settings.ollama_chat_model,
        "koboldcpp_base_url": settings.koboldcpp_base_url,
        "koboldcpp_model": settings.koboldcpp_model,
        "koboldcpp_context_limit": settings.koboldcpp_context_limit,
        "koboldcpp_roles": settings.koboldcpp_roles,
        "research_provider": settings.research_provider,
        "tavily_configured": bool(settings.tavily_api_key),
        "vector_enabled": settings.vector_enabled,
        "env": settings.env,
    }


@router.patch("")
def update_settings(payload: SettingsUpdate):
    if payload.llm_default_provider is not None:
        val = payload.llm_default_provider.lower().strip()
        if val not in {"openrouter", "ollama", "mock"}:
            raise HTTPException(status_code=422, detail="llm_default_provider must be openrouter, ollama, or mock")
        settings.llm_default_provider = val

    if payload.openrouter_api_key is not None:
        key = payload.openrouter_api_key.strip()
        settings.openrouter_api_key = key if key else None

    if payload.openrouter_base_url is not None:
        settings.openrouter_base_url = payload.openrouter_base_url.strip()

    if payload.ollama_base_url is not None:
        settings.ollama_base_url = payload.ollama_base_url.strip()

    if payload.ollama_chat_model is not None:
        settings.ollama_chat_model = payload.ollama_chat_model.strip() or None

    for field in ("koboldcpp_base_url", "koboldcpp_model", "koboldcpp_context_limit", "koboldcpp_roles"):
        value = getattr(payload, field)
        if value is not None:
            setattr(settings, field, value)

    if payload.research_provider is not None:
        val = payload.research_provider.lower().strip()
        if val not in {"tavily", "mock"}:
            raise HTTPException(status_code=422, detail="research_provider must be tavily or mock")
        settings.research_provider = val

    if payload.tavily_api_key is not None:
        key = payload.tavily_api_key.strip()
        settings.tavily_api_key = key if key else None

    logger.info("Settings updated: provider=%s, research=%s", settings.llm_default_provider, settings.research_provider)
    return get_settings()


class ProviderTestRequest(BaseModel):
    provider: str
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    model: str | None = None
    context_limit: int | None = Field(default=None, ge=4096, le=32768)


@router.post("/test")
async def test_provider(payload: ProviderTestRequest):
    from app.core.llm.gateway import KoboldCppProvider, LLMGateway
    prov = payload.provider.lower().strip()
    if prov not in {"openrouter", "ollama", "mock", "koboldcpp"}:
        raise HTTPException(status_code=422, detail="Unknown provider")

    key = payload.api_key or settings.openrouter_api_key
    url = payload.base_url or (settings.ollama_base_url if prov == "ollama" else settings.openrouter_base_url)

    try:
        if prov == "koboldcpp":
            local = KoboldCppProvider(
                payload.base_url or settings.koboldcpp_base_url,
                payload.model or settings.koboldcpp_model,
                payload.context_limit or settings.koboldcpp_context_limit,
            )
            gateway = LLMGateway(koboldcpp=local, koboldcpp_roles=("validator",))
            resp = await gateway.generate_for_role("Reply with: LFLLME is ready.", role="validator", max_tokens=24)
        else:
            gateway = LLMGateway(
                default_provider=prov,
                ollama_url=url if prov == "ollama" else settings.ollama_base_url,
                ollama_chat_model=payload.model or settings.ollama_chat_model,
                openrouter_api_key=key if prov == "openrouter" else None,
                openrouter_base_url=url if prov == "openrouter" else settings.openrouter_base_url,
            )
            resp = await gateway.generate("Say 'LFLLME is ready' in 5 words.", tier="cheap", provider=prov)
        return {
            "ok": True,
            "provider": prov,
            "actual_provider": resp.actual_provider,
            "model": resp.model,
            "latency_ms": resp.latency_ms,
            "reply": resp.content[:150],
        }
    except Exception as exc:
        return {
            "ok": False,
            "provider": prov,
            "error": str(exc),
        }
