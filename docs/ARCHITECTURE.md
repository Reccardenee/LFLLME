# Architecture — LFLLME

> Companion: [User Guide](./USER_GUIDE.md) | Spec: `LFLLME.txt` | Entry: `backend/app/main.py:1`

---

## Table of Contents

- [1. Principles](#1-principles)
- [2. System Overview](#2-system-overview)
- [3. Stack & Versions](#3-stack--versions)
- [4. Repo Layout](#4-repo-layout)
- [5. Config & Bootstrap](#5-config--bootstrap)
- [6. Data Model](#6-data-model)
- [7. API Surface](#7-api-surface)
- [8. LLM Gateway](#8-llm-gateway)
- [9. Agent Pipeline](#9-agent-pipeline)
- [10. Validators](#10-validators)
- [11. Retrieval & Memory](#11-retrieval--memory)
- [12. State & Event Sourcing](#12-state--event-sourcing)
- [13. Long-Horizon Planning & Research](#13-long-horizon-planning--research)
- [14. Frontend Internals](#14-frontend-internals)
- [15. Persistence & Migrations](#15-persistence--migrations)
- [16. Deploy & Compose](#16-deploy--compose)
- [17. Testing & Benchmark](#17-testing--benchmark)
- [18. Known Gaps & Roadmap](#18-known-gaps--roadmap)
- [Appendix A: Full Router Reference](#appendix-a-full-router-reference)
- [Appendix B: File Map](#appendix-b-file-map)
- [Appendix C: Glossary](#appendix-c-glossary)

---

## 1. Principles

LFLLME's architecture rests on three axioms from the spec (`LFLLME.txt:60`):

1. **LLM = reasoning engine.** The language model generates text, but it is never the source of truth.
2. **Project State = source of truth.** All facts, entities, relationships, and events live in the database. The LLM reads them; it does not own them.
3. **Context Compiler = bridge.** A deterministic compiler assembles the prompt from project state, ensuring the LLM operates within a fixed token budget and sees only what matters.

The metaphor is an IDE, not a chatbot. Writers work in a structured project (chapters, scenes, canon, entities) rather than a linear prompt-response loop.

---

## 2. System Overview

```mermaid
graph TB
    subgraph Client
        Browser[Browser / Electron]
    end

    subgraph Frontend
        Nginx[Nginx :3000]
        SPA[React + TipTap SPA]
    end

    subgraph Backend
        FastAPI[FastAPI :8000]
        Orchestrator[Orchestrator]
        Compiler[Context Compiler]
        Validators[6 Validators]
        Gateway[LLM Gateway]
    end

    subgraph Data
        PG[(PostgreSQL + pgvector :5432)]
    end

    subgraph LLM Providers
        OpenRouter[OpenRouter<br/>nvidia/nemotron-3.5-lightning:free]
        Ollama[Ollama<br/>llama3.1:8b / nomic-embed-text<br/>profile: local-llm]
        Mock[Mock Provider<br/>tests/offline]
    end

    Browser --> Nginx --> SPA
    SPA -->|fetch + Electron IPC| FastAPI
    FastAPI --> PG
    FastAPI --> Orchestrator --> Compiler --> Gateway
    Orchestrator --> Validators
    Gateway --> OpenRouter
    Gateway --> Ollama
    Gateway --> Mock
```

**Request lifecycle (reproducible, transactional):**

1. User clicks **Write next scene** (sends `Idempotency-Key` header).
2. `POST /generate` (`backend/app/api/generate.py:1`) creates `GenerationRun` (`queued`, `input_state_version`, `Idempotency-Key` 24h) and enqueues `GenerationJob` via `BackgroundTasks` (`core/jobs/interface.py:1`, worker independent — v2 `arq+Redis` ready). Sync `?sync=true` still supported for tests.
3. Worker runs: **Plan → Retrieve (evidence + graph, query-type aware) → Compile (24k prompt_budget) → Write (structured `proposed_events` without `before`) → Validate (3 layers, 6 validators) → Judge** (up to 2 iterations), persisting `GenerationRunStep` per agent with `duration_ms/tokens`.
4. `GenerationRun` (`validated`, `draft_status=accepted`, `state_status=proposed`, `prompt_hash`, `retrieval_snapshot`, `proposed_events`, `evidence`) returns as JSON with `run_id`.
5. UI shows `DraftArtifact` + per-event checklist; user calls `POST /generation_runs/{id}/commit` — validates whole batch against authoritative `before` (LLM `before` ignored), then atomically `BEGIN → append all Events (typed `payload.after` + `effects` compat) + `DocumentRevision` + `Document.head_revision_id` → `COMMIT` as one transaction. `draft` never silently overwrites `Document`.

---

## 3. Stack & Versions

| Layer | Technology | Version | Source |
|-------|-----------|---------|--------|
| API | FastAPI + Uvicorn | 0.115.6 / 0.34.0 | `backend/requirements.txt:1` |
| ORM | SQLAlchemy + Alembic | 2.0.36 / 1.14.1 | `backend/requirements.txt:3-4` |
| Validation | Pydantic + pydantic-settings | 2.13.3 / 2.7.0 | `backend/requirements.txt:5-6` |
| DB | PostgreSQL 16 + pgvector | pgvector:pg16 | `docker-compose.yml:3` |
| Vector | pgvector (2048-dim via `nvidia/nemotron-3-embed-1b:free`) | 0.3.6 | `backend/requirements.txt:10` |
| LLM | OpenRouter (nemotron-3.5-lightning:free) + nemotron-embed-1b:free 2048d | — | `backend/app/config.py:40-51` |
| Frontend | React 18 + TipTap 2.11 + Vite 6 | ^18.3.1 | `frontend/package.json:1` |
| Desktop | Electron 33 + electron-builder 25 | ^33.0.0 | `frontend/package.json:1` |
| Tests | Vitest 2.1 + Playwright 1.62 | ^2.1.0 | `frontend/package.json:1` |
| Container | Docker multi-stage (6 stages) | python:3.13-slim + node:20-alpine + nginx:alpine | `Dockerfile:1` |

---

## 4. Repo Layout

```
LFLLME/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI app, 20 routers, lifespan
│   │   ├── config.py               # Settings (pydantic-settings)
│   │   ├── db/
│   │   │   ├── session.py          # Engine cache, get_session_factory
│   │   │   └── deps.py             # FastAPI get_db() dependency
│   │   ├── models/                 # 14 SQLAlchemy models
│   │   │   ├── project.py          # projects
│   │   │   ├── document.py         # documents (tree + head_revision_id)
│   │   │   ├── document_revision.py# document_revisions (per-document, immutable)
│   │   │   ├── entity.py           # entities (characters, locations, ...)
│   │   │   ├── fact.py             # facts (canonical/proposed, locked)
│   │   │   ├── memory.py           # memory_chunks (vector retrieval)
│   │   │   ├── event.py            # events (typed envelope: aggregate_type/id, payload + effects compat)
│   │   │   ├── relationship.py     # relationships (temporal graph)
│   │   │   ├── style.py            # style_profiles
│   │   │   ├── version.py          # project_versions (snapshot + branch + event_cursor)
│   │   │   ├── link.py             # document_links (cross-doc references)
│   │   │   ├── generation_run.py   # generation_runs + generation_run_steps (reproducibility)
│   │   │   ├── book_analysis.py    # book_analyses (proposal store + human approve)
│   │   ├── schemas/                # 11 Pydantic request/response schemas
│   │   ├── api/                    # 20 routers
│   │   │   ├── projects.py         # CRUD projects
│   │   │   ├── documents.py        # Document tree + revision events
│   │   │   ├── entities.py         # Characters, locations, ... (event-backed)
│   │   │   ├── facts.py            # Canon facts + lock/unlock (event-backed)
│   │   │   ├── memories.py         # Memory chunks + search
│   │   │   ├── generate.py         # POST /generate → GenerationRun (202 + Idempotency-Key)
│   │   │   ├── generation_runs.py  # GET /generation_runs, POST /{id}/commit (atomic batch)
│   │   │   ├── styles.py           # Style profiles + drift analyze
│   │   │   ├── versions.py         # Snapshot versioning + branching
│   │   │   ├── relationships.py    # Knowledge graph + temporal (event-backed)
│   │   │   ├── events.py           # Event log (typed payload)
│   │   │   ├── state.py            # Project state + replay
│   │   │   ├── outline.py          # Long-horizon outline planner
│   │   │   ├── research.py         # Research agent
│   │   │   ├── benchmark.py        # Synthetic benchmarks + hard gates
│   │   │   ├── export.py           # Export/Import
│   │   │   ├── links.py            # Document cross-references
│   │   │   ├── auth.py             # JWT register/login/me
│   │   │   ├── workspaces.py       # Workspaces + memberships
│   │   │   └── book_analysis.py    # Analyze Book (202) + approve (typed events)
│   │   └── core/                   # Business logic
│   │       ├── llm/gateway.py      # LLMGateway + providers (observable requested/actual, 6 roles)
│   │       ├── compiler/service.py # ContextCompiler (24k prompt_budget, dynamic)
│   │       ├── retrieval/service.py# RetrievalService (evidence + graph + reranker + _full_graph_hop)
│   │       ├── retrieval/classifier.py # Query-type classifier (heuristic v1)
│   │       ├── retrieval/agentic.py# AgenticRetriever (constrained, lineage)
│   │       ├── retrieval/classifier.py # Query-type classifier (7 types)
│   │       ├── research/providers/   # Tavily + mock providers (tavily.py, mock_provider.py, base.py)
│   │       ├── projection/service.py # ProjectionService (event → fact)
│   │       ├── transition.py       # StateTransitionService (event sourcing)
│   │       ├── jobs/interface.py   # GenerationJob abstraction (BackgroundTasks v1, arq v2)
│   │       └── agents/
│   │           ├── contracts.py    # AgentInput/AgentOutput/ValidationViolation
│   │           ├── planner.py      # PlannerAgent
│   │           ├── orchestrator.py # Orchestrator (pipeline + convergence)
│   │           ├── validators.py   # 5 validators
│   │           ├── long_horizon.py # LongHorizonPlanner
│   │           └── research.py     # ResearchAgent
│   ├── alembic/                    # Migrations (single Alembic head)
│   ├── scripts/seed.py             # Demo data seeder
│   ├── benchmark/                  # Benchmark runner + metrics
│   ├── tests/                      # 180 pytest tests (+4 Tavily, +6 retrieval quality, +4 atomic)
│   ├── requirements.txt
│   ├── Dockerfile                  # Standalone backend image
│   └── entrypoint.sh               # DB wait + alembic + uvicorn
├── frontend/
│   ├── src/
│   │   ├── main.tsx                # ReactDOM bootstrap
│   │   ├── App.tsx                 # 3-pane layout (240|1fr|300)
│   │   ├── api.ts                  # API client (BASE = VITE_API_URL || /api || localhost)
│   │   ├── components/
│   │   │   ├── Editor.tsx          # TipTap rich text editor
│   │   │   ├── Outline.tsx         # Document tree sidebar
│   │   │   ├── Inspector.tsx       # Entities/Canon/Style/Benchmark
│   │   │   ├── BranchPanel.tsx     # Versions & branches
│   │   │   ├── ImportPanel.tsx     # JSON import
│   │   │   ├── BenchmarkPanel.tsx  # Benchmark runner UI
│   │   │   └── ProvenanceModal.tsx # Fact provenance detail
│   │   └── __tests__/              # 37 vitest tests
│   ├── electron/                   # Electron main + preload
│   ├── tests/e2e/                  # 9 Playwright tests
│   ├── package.json
│   ├── vite.config.ts
│   ├── nginx.conf                  # SPA + API proxy
│   └── playwright.config.ts
├── Dockerfile                      # Multi-stage build (6 stages)
├── docker-compose.yml              # db + ollama + backend + frontend
├── .env / .env.example             # Configuration
└── LFLLME.txt                      # 60-section spec (1655 lines)
```

---

## 5. Config & Bootstrap

### Settings — `backend/app/config.py:4`

```python
class Settings(BaseSettings):
    database_url: str = "sqlite+pysqlite:///./lfllme.db"
    ollama_base_url: str = "http://localhost:11434"
    ollama_embedding_model: str = "nomic-embed-text"  # 768d fallback; nemotron 2048d via OPENROUTER_EMBEDDING_MODEL
    embedding_dim: int = 2048  # nvidia/nemotron-3-embed-1b:free native 2048d
    vector_enabled: bool = False  # auto-detected via SELECT 1 FROM pg_extension WHERE extname='vector' (main.py:14)
    max_context_tokens: int = 24000
    prompt_budget: int = 24000
    model_context_limit: int = 32768
    reserved_output: int = 8192
    budget_system: int = 2000
    budget_state: int = 5000
    budget_retrieval: int = 5000
    budget_style: int = 3000
    cors_origins: str = "http://localhost:3000,http://localhost:5173,http://localhost:4173"
    env: str = "development"
    openrouter_api_key: str | None = None
    openrouter_cheap_model: str = "nvidia/nemotron-3.5-lightning:free"
    openrouter_planner_model: str | None = None  # per-role overrides (Phase 4)
    openrouter_writer_model: str | None = None
    tavily_api_key: str | None = None
    tavily_base_url: str = "https://api.tavily.com"
    research_provider: str = "tavily"  # mock only when explicitly selected
    llm_default_provider: str = "openrouter"  # mock only when explicitly selected
    # ...
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
```

Provider selection is explicit: `LLM_DEFAULT_PROVIDER=openrouter` requires `OPENROUTER_API_KEY`; the gateway never silently changes providers.

### Bootstrap — `backend/app/main.py:10`

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    engine = get_engine()
    Base.metadata.create_all(bind=engine)  # dev: create tables; prod: alembic
    # Auto-detect pgvector (explicit VECTOR_ENABLED overrides)
    explicit = os.environ.get("VECTOR_ENABLED") or os.environ.get("vector_enabled")
    if explicit is None:
        try:
            has_vector = detect_pgvector(engine)  # SELECT 1 FROM pg_extension WHERE extname='vector' (db/session.py:56)
            if has_vector and not settings.vector_enabled:
                settings.vector_enabled = True
        except Exception:
            pass
    yield
```

On startup: engine is cached via `get_engine()` (`backend/app/db/session.py:1`), tables are auto-created (SQLite path) or migrated via Alembic (PostgreSQL path).

### CORS

```python
# backend/app/config.py: cors_origins="http://localhost:3000,http://localhost:5173"
_cors = [o.strip() for o in settings.cors_origins.split(",")]
app.add_middleware(CORSMiddleware, allow_origins=_cors, ...)
```

Was `["*"]`, now env-driven (`CORS_ORIGINS`). Defaults to localhost dev, production should set explicit origins.

---

## 6. Data Model

```mermaid
erDiagram
    projects ||--o{ documents : contains
    projects ||--o{ entities : contains
    projects ||--o{ facts : contains
    projects ||--o{ memory_chunks : contains
    projects ||--o{ events : contains
    projects ||--o{ relationships : contains
    projects ||--o| style_profiles : has
    projects ||--o{ project_versions : has
    projects ||--o{ document_links : links

    documents ||--o{ documents : parent
    documents ||--o{ document_links : source
    documents ||--o{ document_links : target

    entities ||--o{ facts : has
    entities ||--o{ relationships : source
    entities ||--o{ relationships : target

    documents }o--o{ memory_chunks : produces
    documents }o--o{ events : triggers
```

### 13 Tables

| Table | File | Key Columns | Notes |
|-------|------|-------------|-------|
| `projects` | `models/project.py:1` | `id, name, type, settings (JSON), created_at, updated_at` | Types: novel, essay, paper, screenplay |
| `documents` | `models/document.py:1` | `id, project_id FK, parent_id FK (self), type, position, title, content, doc_metadata, head_revision_id FK` | Tree + revision pointer |
| `document_revisions` | `models/document_revision.py:1` | `id, document_id FK, project_id FK, parent_revision_id FK, content, content_hash, author, generation_run_id FK, revision_metadata, created_at` | Per-document immutable history; draft → revision on commit |
| `entities` | `models/entity.py:1` | `id, project_id FK, type, name, profile (JSON)` | Types: character, location, organization, object, concept |
| `facts` | `models/fact.py:1` | `id, project_id FK, entity_id FK, type, key, value (JSON), status, confidence, source, provenance (JSON), is_locked, version, scope` | Confidence vs authority separate |
| `memory_chunks` | `models/memory.py:1` | `id, project_id FK, document_id FK, chapter_id, scene_id, type, content, embedding (JSON/Vector), entities, topics, chunk_metadata` | Types: raw, episodic, semantic, entity, procedural, working |
| `events` | `models/event.py:1` | `id, project_id FK, type, aggregate_type, aggregate_id, payload (JSON typed), effects (JSON compat), participants, source_document_id FK` | Typed envelope `relationship.trust_changed` etc.; effects retained 2 releases |
| `relationships` | `models/relationship.py:1` | `id, project_id FK, source_entity_id FK, target_entity_id FK, relation, strength, valid_from, valid_to` | Temporal: `valid_from="chapter_1"` |
| `style_profiles` | `models/style.py:1` | `project_id PK FK, profile (JSON), examples (JSON), metrics (JSON)` | One per project |
| `project_versions` | `models/version.py:1` | `id, project_id FK, version_number, parent_version_id FK, branch, snapshot, event_cursor, message` | Snapshot derived from event_cursor |
| `document_links` | `models/link.py:1` | `id, source_project_id FK, source_document_id FK, target_project_id FK, target_document_id FK, relation` | Cross-doc refs |
| `generation_runs` | `models/generation_run.py:12` | `id, project_id FK, branch, request, input_state_version, state_hash, model, prompt_hash, retrieval_snapshot, draft, proposed_events, status, draft_status, state_status, idempotency_key, started_at, completed_at` | Reproducible run, 202 + commit atomic |
| `generation_run_steps` | `models/generation_run.py:56` | `id, run_id FK, step, agent, input_hash, output, duration_ms, tokens, status` | Per-step telemetry |

### Fact Lifecycle — Confidence vs Authority

```
EXTRACTED
   ↓
PROPOSED  (status=proposed, confidence 0.0-1.0)
   ↓
REVIEWED
   ├── REJECTED
   └── CANONICAL  (status=canonical, confidence independent)
          ↓
       LOCKED  (is_locked=True, PATCH 409)
          ↓
     SUPERSEDED  (status=deprecated)
```

Separate concepts: `confidence` (model/human certainty 0.0-1.0) vs `authority` (`proposed` vs `canonical` vs `locked`). A fact can be `confidence 0.99 proposed` or `confidence 0.65 canonical` — human canonizes despite uncertainty. See `CHANGELOG.md` for history.

### Memory Types

| Type | Weight | Purpose |
|------|--------|---------|
| `working` | 1.3 | Current scene context |
| `episodic` | 1.2 | Scene/chapter summaries |
| `semantic` | 1.1 | General knowledge |
| `entity` | 1.1 | Character/location details |
| `raw` | 1.0 | Unprocessed text |
| `procedural` | 1.0 | How-to knowledge |

Weights applied in `hierarchical_search` (`backend/app/core/retrieval/service.py:122`).

---

## 7. API Surface

20 routers + 1 health endpoint. All routers are registered in `backend/app/main.py:53-69` (20 incl. `auth`, `workspaces`, `book_analysis`).

| Router | Prefix | Key Endpoints | File:Line |
|--------|--------|---------------|-----------|
| `projects` | `/projects` | `POST /` `GET /` `GET /{id}` | `api/projects.py:1` |
| `documents` | `/documents` | `POST /` `GET /?project_id` `GET /{id}` | `api/documents.py:1` |
| `entities` | `/entities` | `POST /` `GET /?project_id` `GET /{id}` | `api/entities.py:1` |
| `facts` | `/facts` | `POST /` `GET /?project_id&status` `GET /{id}` `PATCH /{id}` `POST /{id}/lock` `POST /{id}/unlock` | `api/facts.py:1` |
| `memories` | `/memories` | `POST /` `POST /search` | `api/memories.py:1` |
| `generate` | `/generate` | `POST /` → `Orchestrator.generate()` | `api/generate.py:1` |
| `styles` | `/styles` | `POST /` `GET /{project_id}` `PUT /{id}` `DELETE /{id}` `POST /{id}/analyze` | `api/styles.py:1` |
| `versions` | `/versions` | `POST /` `GET /?project_id&branch` `GET /{id}` `GET /branch/{pid}/{branch}/head` | `api/versions.py:1` |
| `relationships` | `/relationships` | `POST /` `GET /?project_id&at` `GET /graph?project_id&entity_id&depth&at` `DELETE /{id}` | `api/relationships.py:1` |
| `events` | `/events` | `POST /` `GET /?project_id&type` `GET /{id}` | `api/events.py:1` |
| `state` | `/projects` | `GET /{id}/state` `POST /{id}/replay` | `api/state.py:1` |
| `outline` | `/projects` | `POST /{id}/outline` `GET /{id}/outline` | `api/outline.py:1` |
| `research` | `/research` | `POST /` `GET /?project_id` | `api/research.py:1` |
| `benchmark` | `/benchmark` | `POST /run` `GET /results` `GET /health` `POST /stress/retrieval` | `api/benchmark.py:1` |
| `export` | `/projects` | `GET /{id}/export?format=json\|md` `POST /{id}/import` | `api/export.py:1` |
| `links` | `/links` | `POST /` `GET /?project_id&document_id` `GET /{id}` `DELETE /{id}` | `api/links.py:1` |
| `generation_runs` | `/generation_runs` | `GET /?project_id` `GET /{id}` `GET /{id}/steps` `GET /{id}/trace` (observability) `POST /{id}/commit` (atomic batch) | `api/generation_runs.py:44` |
| `auth` | `/auth` | `POST /register` `POST /login` `POST /logout` `GET /me` | `api/auth.py:1` |
| `workspaces` | `/workspaces` | `POST /` `GET /` `POST /{id}/members` | `api/workspaces.py:1` |
| `book_analysis` | `/projects` | `POST /{id}/book-analysis` (202 async) `GET /{id}/book-analysis` `GET /{id}/book-analysis/{analysis_id}` `POST /{id}/book-analysis/{analysis_id}/approve` (typed events, 422 on bad index/locked fact) | `api/book_analysis.py:22` |
| health | `/` | `GET /health` (`vector_enabled`, `actual_provider`) | `main.py:72` |

### Generate Endpoint — `backend/app/api/generate.py:1` (reproducible, idempotent)

**Request headers:** `Idempotency-Key: <uuid>` (optional, 24h per `project_id` — same key+same body → same `run_id`, same key+different body → `409`)

**Request:**
```json
{
  "project_id": "...",
  "task": "Write scene where Marco confronts Maria",
  "context": {
    "canon": "Marco is 34, Maria is 28...",
    "character_state": {"Marco": {"lacks_knowledge": ["Elena's killer"]}},
    "plot_state": "Chapter 3, rising tension",
    "previous_scene": "Marco arrived at the market...",
    "style_profile": {"pov": "close third", "tense": "past"},
    "constraints": "Do not reveal killer before chapter 30",
    "use_agentic": false,
    "document_id": "scene-1-id (optional for DraftArtifact → DocumentRevision on commit)"
  }
}
```

**Response (`GenerationResult` + `GenerationRun`):**
```json
{
  "draft": "Marco stepped into the market...",
  "scene_plan": {"goal": "...", "characters": [...], ...},
  "validations": [{"success": true, "violations": [...], ...}],
  "accepted": true,
  "iterations": 1,
  "execution_log": [{"agent": "Planner", ...}, {"agent": "Writer", "model": "mock", "requested_provider":"ollama","actual_provider":"mock","fallback_reason":"ollama_unavailable"}],
  "proposed_events": [{"event_type": "relationship.trust_changed", "entity_id": "maria-id", "after": 0.2, "reason": "distrust phrase", "evidence": ["span_42"]}],
  "evidence": [{"chunk_id": "...", "reasons": ["same_entity:Maria","via_entity_graph","query_type:continuity"]}],
  "run_id": "generation-run-uuid",
  "draft_status": "accepted",
  "state_status": "proposed",
  "input_state_version": "e12-f8-a1b2c3d4",
  "prompt_hash": "f022cbeae902"
}
```
`POST /generation_runs/{id}/commit` then atomically appends Events (typed `payload.after` + `authoritative_before` in `event_metadata`) + `DocumentRevision` + updates `Document.head_revision_id` in one transaction.

---

## 8. LLM Gateway

KoboldCpp can serve selected chat roles through its local
`/v1/chat/completions` endpoint. The opt-in roles are planner, validator,
writer, and revision. Embeddings follow the existing default provider.
When either writing role is assigned to KoboldCpp, the context compiler
scales its section allocations to fit the server's configured context and
leave room for output. The gateway rejects over-budget requests and
truncated responses. The run and its steps record the actual writing model,
the validator model, and available token counts.

**File:** `backend/app/core/llm/gateway.py:1`

### Architecture

```python
LLMGateway
├── MockProvider        # Deterministic, hash-based embeddings (tests/offline)
├── OllamaProvider      # Local: POST /api/generate, /api/embeddings
└── OpenRouterProvider  # Remote: POST /chat/completions (Bearer token)
```

### Provider Selection

```python
# gateway.py:228 — TIER_MODELS
TIER_MODELS = {
    "cheap":   {"ollama": "llama3.1:8b",  "openrouter": "nvidia/nemotron-3.5-lightning:free"},
    "medium":  {"ollama": "llama3.1:8b",  "openrouter": "nvidia/nemotron-3.5-lightning:free"},
    "large":   {"ollama": "qwen2.5:32b",  "openrouter": "nvidia/nemotron-3.5-lightning:free"},
}
```

### Auto-Switch Logic — `gateway.py:256-260`

```python
if openrouter_api_key:
    self.providers["openrouter"] = OpenRouterProvider(...)
    # No automatic provider switching; mock is explicit.
```

When `OPENROUTER_API_KEY` is set in `.env`, the gateway automatically upgrades from mock to OpenRouter. No code changes needed.

### Observable Provider Mode — `LLMResponse:requested/actual/fallback_reason`

`LLMResponse` now exposes `requested_provider`, `actual_provider`, `fallback_reason`, `latency_ms`, `error`. Dev: `ollama` unavailable → `actual=mock, fallback_reason=ollama_unavailable` with mock content but marked; Prod (`env=production`) → hard-fail (`fallback blocked`), not silent. `GET /health` and `GenerationRun.model_version` surface `actual_provider`.

### Token Estimation

`estimate_tokens(text) = len(text) // 4` (`backend/app/core/compiler/service.py:30`). Rough heuristic — 4 characters per token average.

---

## 9. Agent Pipeline

**File:** `backend/app/core/agents/orchestrator.py:26`

The Orchestrator never generates prose. It decides: which agents to run, in what order, when to stop.

    ```mermaid
    sequenceDiagram
        participant U as User
        participant G as POST /generate
        participant O as Orchestrator
        participant P as Planner
        participant R as Retriever
        participant C as Context Compiler
        participant W as Writer (LLM)
        participant V as 6 Validators
        participant J as Judge

        U->>G: task + context
        G->>O: AgentInput
        O->>P: plan(inp)
        P-->>O: scene_plan

        alt agentic
            O->>R: agentic_retrieve(query, top_k=5)
            R-->>O: chunks + expanded queries + evidence
        else simple
            O->>R: search_with_evidence(query, top_k=5)
            R-->>O: chunks + reasons + source
        end

        O->>C: compile(canon, chars, plot, retrieved, style, task)
        C-->>O: prompt (24k budget, dynamic)

        loop max_iterations + 1 (default: 2)
            O->>W: generate(prompt, tier=large/medium + structured)
            W-->>O: draft + proposed_events + evidence
            O->>V: validate(draft) × 6 (3 layers)
            V-->>O: violations[] + state_transition warnings
            O->>J: check high_severity count
            alt high == 0
                J-->>O: accept
            else high > 0 AND iterations < max
                J-->>O: revise (append violations to prompt)
            else high > 0 AND iterations >= max
                J-->>O: ask_user (accepted=false)
            end
        end

        O-->>G: GenerationResult (draft + proposed_events + evidence)
        G-->>U: JSON response
    ```

### 4 Stages

1. **Plan** (`PlannerAgent.plan()` — `backend/app/core/agents/planner.py:1`): Extracts characters, location, facts from context; builds `scene_plan` with goal, events, emotional arc.

2. **Retrieve** (simple or agentic):
   - **Simple** (`RetrievalService.search()` — `backend/app/core/retrieval/service.py:66`): Cosine similarity (if embeddings) or keyword overlap. Structured filters (type, chapter_id, scene_id) applied before ranking.
   - **Agentic** (`AgenticRetriever.retrieve()` — `backend/app/core/retrieval/agentic.py:24`): Iterative loop (max 3). If top score < 0.6, LLM expands query with entities/topics from top results, re-searches.

3. **Compile** (`ContextCompiler.compile()` — `backend/app/core/compiler/service.py:53`): Assembles prompt from 10 sections, each truncated to its budget allocation. Priority order: Instructions → Canon → Character State → Plot State → Previous Scene → Retrieved Context → Style Profile → Style Examples → Current Task → Constraints.

4. **Write → Validate → Judge** (convergence loop — `orchestrator.py:96`):
   - **Write**: `LLMGateway.generate(prompt, tier="large")` for first, `"medium"` for revisions + structured `proposed_events` JSON block (deterministic fallback extracts `TRUST_CHANGED` etc.).
   - **Validate**: All 6 validators (3 layers) run. Each returns `AgentOutput` with `violations[]`.
   - **Judge**: If 0 high-severity violations → accept. If violations remain and iterations < max → append revision instructions and retry. If max reached → `accepted=false`, return to user. Evidence (`evidence`, `facts_used`, `proposed_events`) returned for explainability (not just prose).

### Context Compiler Budget — `compiler/service.py:5` (24k unified)

| Section | Budget (tokens) | Notes |
|---------|-----------------|-------|
| `instructions` (SYSTEM) | 2,000 | |
| `canon` | 1,000 | part of STATE 5k |
| `character_state` | 2,000 | part of STATE |
| `plot` | 1,000 | part of STATE |
| `previous_scene` | 2,000 | was 4,000 — rebalanced to fit 24k |
| `retrieved_passages` | 4,000 | |
| `style` | 3,000 | was 2,000 |
| `examples` | 5,000 | was 4,000 |
| `task` | 2,000 | now inside allocation (was separate) |
| `constraints` | 2,000 | was 1,000 separate |
| **Total** | **24,000** | `MAX_PROMPT_TOKENS` (`model_context_limit` 32768, `reserved_output` 8192) |

Dynamic rebalancer (`with_dynamic_rebalance`): if no relationships → -1000 state → +60% retrieval / +40% style; if no previous_scene → 500 + frees 1500; if no style examples → 4000 + frees 1000.

---

## 10. Validators — 3 Layers

**File:** `backend/app/core/agents/validators.py:1` — 6 validators (was 5, now + `StateTransitionValidator`).

| Validator | Layer | Severity | Blocks? | Logic |
|-----------|-------|----------|---------|-------|
| `ContinuityValidator` | 1 deterministic | `high` | Yes | Age 80-char window, **locked `max_*` numeric, premature reveal (`killer` near entity), unknown entity `character X`**. Enhanced from placeholder. |
| `WorldRuleValidator` | 1 deterministic | `high` | Yes | Teleport line-of-sight, magic sacrifice, numeric limits (line 153). |
| `CharacterValidator` | 2 semantic | `high` | Yes | `lacks_knowledge` — draft shows character knowing forbidden fact (line 105). |
| `StateTransitionValidator` | 3 graph/state | `medium` | No (advisory) | Compares `Before (relationships trusts/distrusts, trust_* facts)` vs draft distrust phrases → `state_transition_detected`. Informs judge, not block. |
| `CitationValidator` | 2 semantic | `medium` | No | Claim without citation, provenance `source` missing. Always `success=True` (line 262). |
| `StyleValidator` | 1 deterministic | `low` | No | Sentence length drift >50%. Always `success=True` (line 309). |

**Convergence policy** (`orchestrator.py:124`): Only `high` severity violations trigger revision. `medium`/`low` advisory (including Layer 3 state transitions). Structured `proposed_events` from LLM are validated before event append.

---

## 11. Retrieval & Memory

### Simple Retrieval — `backend/app/core/retrieval/service.py:27`

**Scoring:**
- If both `query_embedding` and `chunk.embedding` exist → `cosine_similarity(a, b)` (line 98).
- Otherwise → `keyword_score(query, content)` = token overlap ratio (line 100).
- Entity match boost: `+0.1` (line 103).

**Filters** applied before ranking (line 77-86):
- `type` → DB filter
- `chapter_id` → DB filter
- `scene_id` → DB filter
- `entity` → Python filter (SQLite JSON compat, line 91-93)

### Hierarchical Search — `service.py:109`

Searches 2x top_k, re-weights by memory type (line 122):
```
working: 1.3 > episodic: 1.2 > semantic: 1.1 = entity: 1.1 > raw: 1.0 = procedural: 1.0
```

### Evidence Retrieval — `backend/app/core/retrieval/service.py: search_with_evidence`

Evidence retrieval `search_with_evidence` returns `RetrievalEvidence{chunk, score, reasons:[semantic_similarity, same_entity:Maria, via_document_link], source:{document_id, scene_id}}` — not just score.

### Contradiction & Reranker — `service.py:200` + `service.py:275`

Contradiction-aware: `_classify_contradiction` returns `CONSISTENT/CONTRADICTORY/SUPERSEDED` (age/trust/alive 80-char) → `rerank` combines `memory_priority + entity_boost 0.1 + temporal_boost 0.005*cap0.05 - contradiction 0.5/0.3`.

### Graph Retrieval — `service.py: graph_traversal_search`

Knowledge-graph blend: vector + graph + document_links + temporal, query-type aware (narrative 0.55/0.15 vs continuity 0.20/0.35). Traverses Documents↔Entities↔Facts↔Events↔Relationships↔Memory.

### Agentic Retrieval — `backend/app/core/retrieval/agentic.py:12`

Iterative query→retrieve→reason→new query loop — constrained:

1. Embed query → search → merge results by ID (keep highest score).
2. If top score < 0.6 and results exist → extract entities/topics from top 2 chunks.
3. LLM expands query **only using observed entities/topics** — prompt forbids inventing new characters/events; safety filter falls back to keyword if new proper nouns >=2.
4. If new query unseen → repeat. Max 3 iterations.
5. Returns all merged chunks sorted by score.

---

## 12. State & Event Sourcing — Authoritative Event Store

**File:** `backend/app/core/transition.py:1` + `backend/app/core/projection/service.py:1` + `backend/app/models/event.py:EventType`

### Typed Event Envelope (current, `payload.after` only)

```json
{
  "type": "relationship.trust_changed",
  "aggregate_type": "relationship",
  "aggregate_id": "marco:maria",
  "payload": {"after": 0.2, "reason": "distrust phrase", "evidence": ["span_42"]},
  "effects": {"trust_Maria": 0.2},  // deprecated compat, 2 releases
  "event_metadata": {"run_id": "...", "authoritative_before": 0.8}
}
```
`before` is never supplied by LLM — server recomputes `authoritative_before` from projection at `input_state_version`. Apply validates `before→after` atomically.

### Authoritative Store — `Event` is source of truth, `Fact` is projection

Event types (`FACT_CREATED`, `USER_CHANGED_FACT`, `USER_LOCKED_FACT`, etc.) in `models/event.py`. Every human edit (`PATCH /facts/{id}`, `/lock`, `/unlock`) appends an `Event` (`USER_CHANGED_FACT` etc.) before mutating — audit trail for replay/branch/diff/undo. `POST /events` projects via `StateTransitionService` immediately.

Projection helper `append_event_and_project(project_id, type, effects, participants)` in `core/projection/service.py` flushes Event then calls `transition.apply_event`.

### `apply_event(event)` — `transition.py:16`

For each key in `event.effects`:
1. Normalize value: extract `after`, `value`, or raw.
2. Look up `Fact` by `project_id + key`.
3. If exists → update `value`, increment `version`, append provenance.
4. If not → create new `Fact` with `status="canonical"`, `source=f"event:{event.id}"`.

### `replay_project(project_id, up_to)` — `transition.py:82` + `api/state.py: replay`

Replays all events up to a point (deterministic, via same `apply_event`):
- `up_to=int` → take first N events.
- `up_to=str` (event ID) → include up to that event.
- `up_to=str` (timestamp like `"chapter_15"`) → parse digits, filter `parse(event.timestamp) <= up_to`.

Branching (`models/version.py:1`) now builds on event offsets — `snapshot` is derived, not source.

---

## 13. Long-Horizon Planning & Research

### Long-Horizon Planner — `backend/app/core/agents/long_horizon.py:22`

Generates multi-chapter outlines:

- **Deterministic** (`plan_outline()` — line 31): Cycles through title pool (`["The Letter", "Veyra", "The Market", ...]`), assigns goals (advance thread / respect constraint / develop toward climax), creates 3 scenes per chapter.
- **LLM-refined** (`plan_outline_llm()` — line 70): Calls LLM to refine titles, falls back to deterministic on error.

**Output:** `list[ChapterPlan]` with index, title, goal, 3 scenes, required_facts, open_threads, constraints.

### Research Agent — `backend/app/core/agents/research.py:1` + `core/research/providers/tavily.py:1`

Real `TavilyProvider` `POST https://api.tavily.com/search` (`search_depth:advanced, include_answer:true`, score→confidence 0.5-0.9) with `MockSearchProvider` fallback. `ResearchAgent._build_provider()` selects Tavily if `tavily_api_key` + `research_provider==tavily` else mock; on `Timeout/429/malformed` logs and falls back to synthetic. Creates:
- `Fact` (status=`proposed`, source=`research_agent`, provenance `source_url/title/published_at/retrieved_at/evidence_span/provider`) for each finding.
- `MemoryChunk` (type=`semantic`) for retrieval.

---

## 14. Frontend Internals

### Layout — `frontend/src/App.tsx:43`

```
┌─────────────────────────────────────────────────┐
│ Header: LFLLME + project-select + New + badges  │
├────────┬───────────────────────────┬────────────┤
│Outline │ Editor (TipTap)          │ Inspector  │
│ 240px  │ flex: 1                  │ 300px      │
│        │                          │            │
├────────┴───────────────────────────┴────────────┤
│ Footer: Write + Explain + Export MD/JSON        │
└─────────────────────────────────────────────────┘
```

### Components

| Component | File | Purpose |
|-----------|------|---------|
| `Editor` | `components/Editor.tsx:1` | TipTap with StarterKit + Placeholder. Toolbar: H1/H2/Bold/Italic/List. Word count. |
| `Outline` | `components/Outline.tsx:1` | Fetches `getDocuments()`, builds tree by `parent_id`, sorted by `position`. Falls back to `MOCK_TREE` if backend offline. `isLive` badge. |
| `Inspector` | `components/Inspector.tsx:1` | `Promise.allSettled` for entities, facts, style. Renders first 4 entities, 6 facts, style metrics. Mounts BranchPanel, ImportPanel, BenchmarkPanel, ProvenanceModal. |
| `BranchPanel` | `components/BranchPanel.tsx:1` | Lists versions by branch. Creates snapshots. |
| `ImportPanel` | `components/ImportPanel.tsx:1` | File upload `.json` → `POST /projects/{id}/import`. Remaps IDs preserving hierarchy. |
| `BenchmarkPanel` | `components/BenchmarkPanel.tsx:1` | Runs `POST /benchmark/run` for small/medium sizes. Shows overall + 7 metric grid. |
| `ProvenanceModal` | `components/ProvenanceModal.tsx:1` | Opens on fact click. Shows `GET /facts/{id}` — key, value, source, confidence, is_locked, provenance JSON. |
| `GenerationModal` | `components/GenerationModal.tsx:1` | DraftArtifact + per-event checklist + atomic commit (6-step stepper 24k). |
| `RelationshipGraph` | `components/RelationshipGraph.tsx:1` | Temporal `at` scrubber `chapter_1/5/12/18/30`, SVG circle layout, `via_graph_hop`. |

### API Client — `frontend/src/api.ts:1`

`export const BASE = import.meta.env.VITE_API_URL || (hostname!==localhost ? "/api" : "http://localhost:8000")` (`api.ts:2` hostname-based, not `prod` flag). Single source; `BranchPanel`, `ImportPanel`, `BenchmarkPanel`, `ProvenanceModal`, `App.tsx` import `API_BASE`. `vite.config.ts` dev proxy `/api → localhost:8000`; `nginx.conf` prod proxy `/api/ → backend:8000/`.

---

## 15. Persistence & Migrations

### Engine — `backend/app/db/session.py:1`

- `get_engine(url)`: Caches engine in `_default_engine`. SQLite uses `StaticPool` + `check_same_thread=False`. PostgreSQL uses `psycopg2`.
- `get_session_factory(engine)`: Returns `sessionmaker`.
- `reset_engine_cache()`: Clears cached engine (used in tests).

### Migrations — `backend/alembic/`

Three Alembic heads:
1. `267e54151d55` — Initial schema (all 9 tables).
2. `86e4a4aef720` — Add `document_links` + outline support.
3. `9a1b2c3d4e5f` — Add `generation_runs` + `document_revisions` + typed envelope (`aggregate_type/id`, `payload`).

`env.py` imports all models, sets `target_metadata = Base.metadata`.

### Entrypoint — `backend/entrypoint.sh:1`

```sh
case "$DATABASE_URL" in
  *sqlite*|*:memory:*) echo "skip pg_isready";;
  *) until python -c "import psycopg2; psycopg2.connect(...)"; do sleep 2; done;;
esac
if [ "$ENV" = "production" ]; then
  alembic upgrade head  # fail hard — never hide schema error
else
  alembic upgrade head || python -c "from app.db.session import Base, get_engine; Base.metadata.create_all(bind=get_engine())"
fi
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Development allows `create_all` fallback; **production fails hard** on migration error.

---

## 16. Deploy & Compose

### Docker Compose — `docker-compose.yml:1`

| Service | Image | Port | Profile | Healthcheck |
|---------|-------|------|---------|-------------|
| `db` | `pgvector/pgvector:pg16` | 5432 | always | `pg_isready -U lfllme` |
| `ollama` | `ollama/ollama:latest` | 11434 | `local-llm` | — |
| `backend` | `lfllme-backend` (build) | 8000 | always | `httpx.get(/health)` |
| `frontend` | `lfllme-frontend` (build) | 3000→80 | `web` | — |

**Usage:**
```bash
# Minimal (backend + db only)
docker compose up -d

# Full web stack
docker compose --profile web up -d --build

# With local LLM (Ollama)
docker compose --profile local-llm --profile web up -d --build
# Then: docker exec ollama ollama pull nomic-embed-text
#        docker exec ollama ollama pull llama3.1:8b
```

### Nginx — `frontend/nginx.conf:1`

```nginx
server {
    listen 80;
    root /usr/share/nginx/html;
    location / { try_files $uri $uri/ /index.html; }          # SPA fallback
    location /api/ { proxy_pass http://backend:8000/; ... }    # API proxy
    location /health { return 200 "ok"; }
}
```

Browser → Nginx `/api/*` → `backend:8000`; dev `Vite /api` proxy → `FastAPI`. Same browser-visible contract in both envs.

### Multi-Stage Dockerfile — `Dockerfile:1`

```
Stage 1: python-deps    → pip install -r requirements.txt
Stage 2: node-deps      → npm ci
Stage 3: backend         → python:3.13-slim + site-packages + alembic + entrypoint
Stage 4: frontend-builder → node:20-alpine + npm run build → dist/
Stage 5: frontend        → nginx:alpine + dist/ + nginx.conf
Stage 6: electron-builder → npm run build && npm run electron:build (optional)
```

---

## 17. Testing & Benchmark

### Test Counts

| Suite | Count | Framework | Location |
|-------|-------|-----------|----------|
| Backend unit | 141 | pytest + pytest-asyncio | `backend/tests/` |
| Frontend unit | 37 | Vitest + jsdom + Testing Library | `frontend/src/__tests__/` |
| E2E | 9 | Playwright | `frontend/tests/e2e/` |
| **Total** | **187** | | |

### Benchmark — `backend/benchmark/` (Hard Gates)

**Runner** (`benchmark/runner.py:1`): Synthetic scales:
- `small`: 50 chunks (~20k tokens)
- `large`: 800 chunks (~400k tokens)

**7 Metrics + 6 Hard Gates** (`benchmark/metrics.py:1`):
Metrics 1-7 as before:
1. `continuity_accuracy` 2. `character_consistency` 3. `style_consistency` 4. `retrieval_recall` 5. `context_efficiency` 6. `revision_rate` 7. `acceptance_rate` → `overall` = mean.

**Hard gates** (production fail if violated):
- `locked_fact_violation_rate == 0` else FAIL
- `timeline_violation_rate == 0` else FAIL
- `premature_reveal_rate == 0` else FAIL
- `state_corruption_rate == 0` else FAIL
- `provenance_coverage >= 0.8` else FAIL
- `branch_divergence_correctness`

`production_pass()` + `overall_gated` — average no longer hides catastrophes.

---

## 18. Known Gaps & Roadmap

| Gap | Location | Status | Next |
|-----|----------|--------|------|
| Validators keyword-heavy | `core/agents/validators.py:1` | 3 layers: L1 deterministic (locked `max_*`, premature reveal, unknown entity), L2 semantic, L3 graph/state (`StateTransitionValidator`) — LLM classification still TODO | Add LLM-based L2 checks |

Previously resolved: retrieval full hop `service.py:321` `_full_graph_hop` + `via_event`/`via_graph_hop`/`via_seed_entity`, `document_links` `via_document_link` `service.py:439`, role-specific overrides `gateway.py:262`/`config.py:45`, Tavily real search `research/providers/tavily.py:1`; mock only when explicitly selected (`tests/unit/test_tavily_provider.py`), Zustand removed (`frontend/package.json:27`), `vector_enabled` auto-detect `main.py:14` `session.py:56` (two CI jobs vanilla/vector), `MockProvider.embed()` 8-dim acceptable for tests | — | — | — |

---

## Appendix A: Full Router Reference

See [Section 7: API Surface](#7-api-surface) for the complete router table with endpoints and file locations.

### State Endpoint — `backend/app/api/state.py:1`

- `GET /projects/{id}/state` — Returns full project snapshot: project, documents, entities, facts, relationships, events, style, versions, stats.
- `POST /projects/{id}/replay` — `{up_to: "chapter_15" | event_id | count}` → applies `StateTransitionService.replay_project()`, returns updated facts.

### Outline Endpoint — `backend/app/api/outline.py:1`

- `POST /projects/{id}/outline` — `{target_chapters, premise, open_threads, constraints, persist}` → `LongHorizonPlanner.plan_outline()` or `plan_outline_llm()`. If `persist=true`, creates `chapter` + 3 `scene` documents per chapter.
- `GET /projects/{id}/outline` — Returns chapters + scenes tree.

---

## Appendix B: File Map

### Backend Core (`backend/app/core/`)

| File | Purpose |
|------|---------|
| `llm/gateway.py` | LLMGateway + Mock/Ollama/OpenRouter + `ROLE_CONFIG` `generate_for_role` + real OpenRouter embeddings |
| `compiler/service.py` | ContextCompiler, `BudgetAllocation` 24k + `with_dynamic_rebalance`, estimate_tokens, truncate_to_tokens |
| `retrieval/service.py` | RetrievalService, `RetrievalEvidence`, `search` + `search_with_evidence` (reasons/source) + `graph_traversal_search` + hierarchical |
| `retrieval/agentic.py` | AgenticRetriever (constrained expansion — observed vocab only, proper-noun filter) |
| `projection/service.py` | `ProjectionService` `append_event_and_project` (event authoritative) |
| `transition.py` | StateTransitionService (event→fact) — now called by `events POST` projection |
| `agents/contracts.py` | AgentInput, AgentOutput, ValidationViolation |
| `agents/planner.py` | PlannerAgent |
| `agents/orchestrator.py` | Orchestrator, `GenerationResult` (+ `proposed_events`, `evidence`, `facts_used`, `warnings`) 6 validators + structured proposal |
| `agents/validators.py` | `ContinuityValidator` L1 + `CharacterValidator` L2 + `StateTransitionValidator` L3 + `WorldRuleValidator` + `CitationValidator` + `StyleValidator` |
| `agents/long_horizon.py` | LongHorizonPlanner, ChapterPlan |
| `agents/research.py` | ResearchAgent — Tavily real; mock only when explicitly selected, timeout/429 handling |
| `research/providers/tavily.py` | TavilyProvider `POST /search` advanced |
| `research/providers/mock_provider.py` | MockSearchProvider deterministic |
| `retrieval/classifier.py` | Query-type classifier (7 types) |
| `jobs/interface.py` | GenerationJob BackgroundTasks v1, arq+Redis v2 |

### Frontend Components (`frontend/src/components/`)

| File | Purpose |
|------|---------|
| `Editor.tsx` | TipTap rich text editor with toolbar |
| `Outline.tsx` | Document tree sidebar (live; explicit mock mode only) |
| `Inspector.tsx` | Right panel: entities, canon facts, style, branches, import, benchmark, provenance |
| `BranchPanel.tsx` | Version/branch management |
| `ImportPanel.tsx` | JSON project import with ID remapping |
| `BenchmarkPanel.tsx` | Benchmark runner with 7-metric display |
| `ProvenanceModal.tsx` | Fact provenance detail overlay |

---

## Appendix C: Glossary

| Term | Definition |
|------|-----------|
| **Canon** | Canonical facts — the single source of truth for a project. Status `canonical`, optionally `is_locked`. |
| **Provenance** | Metadata tracing a fact's origin: which event/document/extraction created it, confidence, human confirmation. |
| **Working Memory** | In-progress context for the current scene being written. Highest retrieval weight (1.3). |
| **Episodic Memory** | Scene/chapter-level summaries. Second-highest weight (1.2). |
| **Temporal Graph** | Relationships with `valid_from`/`valid_to` (chapter markers) — e.g., "Marco trusted Maria from chapter 1 to chapter 12". |
| **Event Sourcing** | All state changes flow through `events.effects`. Facts are derived by replaying events, not edited directly. |
| **Context Compiler** | Deterministic prompt assembler with per-section token budgets. Prompt budget 24k (`model_context_limit` 32768, `reserved_output` 8192). |
| **Convergence Loop** | Write→Validate→Judge cycle (max 2 iterations). Only `high` severity violations trigger revision. |
| **Agentic Retrieval** | Iterative retrieve→reason→expand-query loop (max 3 iterations). Uses LLM to improve search when relevance is low. |
| **Scene Plan** | Structured output from PlannerAgent: goal, characters, location, events, emotional arc, constraints. |

## Book Analysis / Build Project

`POST /projects/{project_id}/book-analysis` creates a background analysis for an imported chapter/source. The analyzer reads the selected document and its descendants, runs bounded real-LLM extraction passes, then stores an evidence-backed proposal in `book_analyses`. `GET /projects/{project_id}/book-analysis` and `GET /projects/{project_id}/book-analysis/{analysis_id}` expose status/results. `POST /projects/{project_id}/book-analysis/{analysis_id}/approve` explicitly promotes selected proposals into entities, proposed facts, relationships, timeline events, style profile, and saved knowledge-boundary metadata. Analysis refuses mock-provider fallback.
