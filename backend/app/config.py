from urllib.parse import urlsplit

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


KOBOLDCPP_ROLES = frozenset({"planner", "validator", "writer", "revision"})


def local_koboldcpp_url(value: str) -> str:
    url = urlsplit(value.strip())
    if (
        url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost", "::1"}
        or url.username or url.password or url.path.rstrip("/") or url.query or url.fragment
        or not url.port
    ):
        raise ValueError("Use a loopback KoboldCpp address with a port, such as http://127.0.0.1:5001")
    return value.strip().rstrip("/")


def normalize_koboldcpp_roles(value: str) -> str:
    roles = {role.strip().lower() for role in value.split(",") if role.strip()}
    if roles - KOBOLDCPP_ROLES:
        raise ValueError("KoboldCpp roles can be planner, validator, writer, or revision")
    return ",".join(sorted(roles))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "LFLLME"
    # File-based sqlite for dev (shared across uvicorn workers); postgres for prod
    # Override with DATABASE_URL env var; tests use in-memory via override
    database_url: str = "sqlite+pysqlite:///./lfllme.db"
    # For postgres: postgresql+psycopg2://user:pass@localhost/lfllme
    ollama_base_url: str = "http://localhost:11434"
    ollama_embedding_model: str = "nomic-embed-text"
    ollama_chat_model: str | None = None  # optional override for all Ollama chat roles
    koboldcpp_base_url: str = "http://127.0.0.1:5001"
    koboldcpp_model: str = "koboldcpp/Qwen2.5-7B-Instruct-Q4_K_M"
    koboldcpp_context_limit: int = Field(default=8192, ge=4096, le=32768)
    koboldcpp_roles: str = ""  # comma-separated opt-in roles
    embedding_dim: int = 2048  # nvidia/nemotron-3-embed-1b:free native 2048d (was 768 for nomic-embed-text)
    vector_enabled: bool = False  # set True when pgvector available
    max_context_tokens: int = 24000  # unified prompt budget (Phase 4: was 20k + 3k task/constraints = 23k inconsistency fixed)
    # Phase D: distinguish prompt vs model limits (your #5)
    model_context_limit: int = 32768  # model's total window
    prompt_budget: int = 24000  # input budget (same as max_context_tokens for compat)
    reserved_output: int = 8192  # tokens reserved for generation

    # Budget ownership (Phase 4 — explicit, with dynamic rebalancer)
    # System 2k | State 5k (canon+char+plot) | Retrieval 5k | Style 3k | Task 2k | Constraints 2k | Examples 5k = 24k
    budget_system: int = 2000
    budget_state: int = 5000
    budget_retrieval: int = 5000
    budget_style: int = 3000
    budget_task: int = 2000
    budget_constraints: int = 2000
    budget_examples: int = 5000

    # CORS
    cors_origins: str = "http://localhost:3000,http://localhost:5173,http://localhost:4173"

    # Env flag for entrypoint hardening
    env: str = "development"  # development | production

    # OpenRouter (primary for Docker, easy testing)
    openrouter_api_key: str | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_cheap_model: str = "nvidia/nemotron-3.5-lightning:free"
    openrouter_medium_model: str = "nvidia/nemotron-3.5-lightning:free"
    openrouter_large_model: str = "nvidia/nemotron-3.5-lightning:free"
    # Role-specific overrides — when set, take precedence over tier mapping (Phase 4)
    openrouter_planner_model: str | None = None
    openrouter_writer_model: str | None = None
    openrouter_revision_model: str | None = None
    openrouter_validator_model: str | None = None
    openrouter_research_model: str | None = None
    openrouter_embedding_model: str | None = None
    llm_default_provider: str = "openrouter"  # openrouter | ollama | mock (mock is tests/offline only)

    # Provider retry policy. Keep retries short so 429s do not turn one UI action into minutes of waiting.
    llm_max_retries: int = 2
    llm_retry_base_seconds: float = 1.0
    llm_retry_max_seconds: float = 15.0

    # Research — Tavily web search (Phase 5)
    tavily_api_key: str | None = None
    tavily_base_url: str = "https://api.tavily.com"
    research_provider: str = "tavily"  # tavily | mock (mock must be explicitly selected)

    # Validators — feature flags
    validator_v2: bool = False  # enable LLM-based L2 validator (requires golden corpus to evaluate)
    validator_v2_model: str | None = None

    # Auth — JWT HttpOnly (Phase A) + optional API key later
    jwt_secret_key: str = "dev-only-change-in-production-32chars-min"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24 * 7  # 7 days
    cookie_secure: bool = False  # True in production (https)
    cookie_samesite: str = "lax"

    _local_url = field_validator("koboldcpp_base_url")(local_koboldcpp_url)
    _local_roles = field_validator("koboldcpp_roles")(normalize_koboldcpp_roles)

    @field_validator("vector_enabled", "validator_v2", "cookie_secure", mode="before")
    @classmethod
    def _empty_str_to_bool(cls, v):
        if v == "" or v is None:
            return False
        if isinstance(v, str):
            low = v.lower()
            if low in ("true", "1", "yes", "on"):
                return True
            if low in ("false", "0", "no", "off"):
                return False
        return v


settings = Settings()
