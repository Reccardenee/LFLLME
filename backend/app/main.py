import os
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api import projects, documents, entities, facts, memories, generate, styles, versions, relationships, events, state, benchmark, export, outline, research, links, generation_runs, auth, workspaces, book_analysis, settings as settings_api
from app.db.session import Base, get_engine, detect_pgvector
from app.config import settings
# Ensure all models are imported before create_all
import app.models  # noqa: F401

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Production schema is owned by Alembic. create_all is only a local/dev
    # convenience and must never silently mask a missing migration.
    engine = get_engine()
    if settings.env != "production":
        Base.metadata.create_all(bind=engine)
    # Auto-detect pgvector availability (explicit VECTOR_ENABLED env overrides; empty string means auto-detect)
    explicit = os.environ.get("VECTOR_ENABLED")
    if explicit == "":
        explicit = None
    if explicit is None:
        explicit = os.environ.get("vector_enabled")
        if explicit == "":
            explicit = None
    if explicit is None:
        # Use settings value but treat None? vector_enabled default False → probe if not explicit
        try:
            has_vector = detect_pgvector(engine)
            if has_vector and not settings.vector_enabled:
                # Mutate settings for current process
                settings.vector_enabled = True
                logger.info("vector_enabled auto-enabled via pgvector probe")
            elif not has_vector and settings.vector_enabled:
                logger.info("vector_enabled remains enabled (explicit) but extension not found")
        except Exception as e:
            logger.warning("vector_enabled probe error: %s", e)
    else:
        logger.info("vector_enabled explicit override via env: %s", explicit)
    yield


app = FastAPI(title="LFLLME", version="0.1.0", lifespan=lifespan)

# Phase 5: configurable CORS (was "*" — now env-driven, default localhost dev)
_cors = [o.strip() for o in settings.cors_origins.split(",") if o.strip()] if settings.cors_origins else ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(workspaces.router)
app.include_router(book_analysis.router)
app.include_router(projects.router)
app.include_router(documents.router)
app.include_router(entities.router)
app.include_router(facts.router)
app.include_router(memories.router)
app.include_router(generate.router)
app.include_router(styles.router)
app.include_router(versions.router)
app.include_router(relationships.router)
app.include_router(events.router)
app.include_router(state.router)
app.include_router(benchmark.router)
app.include_router(export.router)
app.include_router(outline.router)
app.include_router(research.router)
app.include_router(links.router)
app.include_router(generation_runs.router)
app.include_router(settings_api.router)


@app.get("/health")
def health():
    provider = settings.llm_default_provider
    configured = (
        provider == "mock"
        or (provider == "openrouter" and bool(settings.openrouter_api_key))
        or provider == "ollama"
    )
    return {
        "status": "ok" if configured else "degraded",
        "service": "LFLLME",
        "version": "0.1.0",
        "env": getattr(settings, "env", "development"),
        "default_provider": provider,
        "actual_provider": provider if configured else None,
        "provider_configured": configured,
        "research_provider": settings.research_provider,
        "research_configured": (
            settings.research_provider == "mock" or bool(settings.tavily_api_key)
        ),
        "vector_enabled": settings.vector_enabled,
        "semantic_embeddings": provider in {"openrouter", "ollama"},
    }

