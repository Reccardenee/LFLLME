# AGENTS.md

## Project overview

LFLLME (Long-Form LLM Engine) is a full-stack writing environment that treats a document as a structured, versioned project rather than a token stream.

The central architectural rules are:

1. **LLM = reasoning/generation engine.** Model output is proposal/draft material, never authoritative project truth.
2. **Project State = source of truth.** Canonical facts, entities, relationships, documents, events, memories, style, versions, book analyses live in persistent state (`backend/app/models/` 14 tables).
3. **Context Compiler = bridge.** Retrieval and structured project state are assembled into a deterministic 24k `prompt_budget` (`model_context_limit` 32768, `reserved_output` 8192) before generation (`backend/app/core/compiler/service.py:5`).
4. **Explicit commit is required for generated state changes.** Generation produces a `GenerationRun` (`generation_runs` + `generation_run_steps`) and typed `payload.after` events (LLM `before` ignored, `authoritative_before` server-derived); it must not silently overwrite canonical state (`backend/app/api/generation_runs.py:44`).

The detailed specification is `LFLLME.txt`. Current implementation details are documented in `docs/ARCHITECTURE.md`; writer-facing behavior is in `docs/USER_GUIDE.md`.

## Repository structure

```text
backend/
  app/
    api/                  # 20 FastAPI routers + /health (projects, documents, entities, facts, memories, generate, generation_runs, styles, versions, relationships, events, state, outline, research, benchmark, export, links, auth, workspaces, book_analysis)
    core/
      agents/             # Planner, orchestrator (`orchestrator.py`), validators (6), long_horizon, research
      compiler/            # Context compiler and token budgeting (24k dynamic)
      jobs/                # Background-job abstraction (`jobs/interface.py` — BackgroundTasks v1, arq+Redis v2 ready)
      llm/                 # Provider gateway and model routing (`llm/gateway.py` — TIER_MODELS + ROLE_CONFIG + observability)
      projection/          # Event -> state projection (`projection/service.py`)
      retrieval/           # Search, graph-aware retrieval, agentic retrieval, classifier
        classifier.py      # Query-type heuristic (narrative/continuity/causal/research/entity/temporal/episodic)
      research/            # Tavily + mock providers (`research/providers/tavily.py`, `mock_provider.py`)
      transition.py        # Event/state transition logic (commit-aware)
    db/                   # SQLAlchemy engine/session + pgvector auto-detect
    models/               # 14 SQLAlchemy models: project, document, document_revision, entity, fact, memory, event, relationship, style, version, link, generation_run (+ steps), book_analysis
    schemas/              # 11 Pydantic API schemas
  alembic/                # Database migrations (single head)
  tests/                  # Unit + integration tests (181 pytest)
  benchmark/              # Retrieval/generation benchmark harness (metrics + runner)
  scripts/seed.py         # Demo data bootstrap
frontend/
  src/
    components/           # Editor, Outline, Inspector, BranchPanel, ImportPanel, BenchmarkPanel, ProvenanceModal, RelationshipGraph, GenerationModal, BookAnalysisPanel
    api.ts                # Frontend API client (BASE = VITE_API_URL || /api || localhost)
  electron/               # Electron main/preload process
  tests/e2e/              # Playwright end-to-end tests
Dockerfile                # 6-stage backend (python-deps) / frontend-builder (node) / frontend (nginx:alpine) / electron-builder
docker-compose.yml       # db (pgvector:pg16) + backend:8000 + frontend:80 (web) + ollama:11434 (local-llm)
LFLLME.txt                # Product/system specification (1655 lines)
```

## Backend development

Use Python 3.13 and the dependencies pinned in `backend/requirements.txt` (`fastapi==0.115.6`, `sqlalchemy==2.0.36`, `pgvector==0.3.6`).

From `backend/`:

```bash
pip install -r requirements.txt
alembic upgrade head              # single migration head; creates lfllme.db unless DATABASE_URL is postgres
python scripts/seed.py            # Demo Novel (Marco/Maria/Elena/Veyra + canon facts + style + memories)
python -m pytest tests -q         # 181 passed
python -m benchmark.runner        # synthetic small/medium/large + 6 hard gates
uvicorn app.main:app --reload --port 8000   # from repo root: uvicorn app.main:app --reload --app-dir backend --port 8000
```

The API runs on `http://localhost:8000`; `/health` (`vector_enabled`, `actual_provider`) and `/docs` are useful smoke checks.

### Database rules

- SQLite is the development/test fallback (`sqlite+pysqlite:///./lfllme.db` or `:memory:` with `StaticPool` in `tests/conftest.py:1`).
- PostgreSQL 16 + pgvector is the intended containerized/prod data store (`pgvector/pgvector:pg16` `docker-compose.yml:3`).
- `vector_enabled` defaults to `False` (`config.py:16`) but `lifespan` in `app/main.py:14` auto-detects `SELECT 1 FROM pg_extension WHERE extname='vector'` via `db/session.py:56` `detect_pgvector`; explicit `VECTOR_ENABLED` env overrides (`docker-compose.yml:44` `VECTOR_ENABLED=${VECTOR_ENABLED:-}` with probe fallback).
- Schema changes must be represented by Alembic migrations in `backend/alembic/versions/`.
- Do not edit generated/cached database or Python bytecode artifacts as source changes.
- Do not use `Base.metadata.create_all()` as a substitute for production migrations. `app/main.py:14` does `create_all` for dev + probe, but `backend/entrypoint.sh:20` fails hard on `alembic upgrade head` when `ENV=production`.

### State and event-sourcing rules

Treat events as the authoritative mutation boundary (`backend/app/models/event.py:54`).

Typed envelope (P0-A): `type`, `aggregate_type`/`aggregate_id`, `payload: {after, reason, evidence}`, `effects` (compat, 2 releases), `event_metadata: {run_id, authoritative_before}`, `participants`, `source_document_id`. Apply via `StateTransitionService.apply_event(event, commit=True/False)` `transition.py:16` → `Fact` projection.

When changing mutable project state:

- Prefer the existing event/projection/transition path instead of directly mutating derived state.
- Preserve provenance and authoritative `before` values on the server side (server recomputes `authoritative_before` at `generation_runs.py:93`; never trust LLM `before`).
- Locked canonical facts must remain immutable and produce the existing `409`/`422` behavior (`facts.py:1`, `generation_runs.py:93`).
- Generated facts/events are proposals until the explicit `GenerationRun` `POST /generation_runs/{id}/commit` atomically validates whole batch then commits `Event`s + `DocumentRevision` + `Document.head_revision_id` in one transaction `generation_runs.py:139`.
- Document generation must preserve revision history via `document_revisions` (`content_hash`, `parent_revision_id`, `generation_run_id`) — never `POST` then silently overwrite `Document.content` outside commit.

Relevant code:

- `backend/app/models/event.py` (EventType: `DOCUMENT_CREATED`, `TRUST_CHANGED`, etc.)
- `backend/app/core/projection/service.py` (`append_event_and_project(commit=)`)
- `backend/app/core/transition.py` (`apply_event(commit=)`)
- `backend/app/api/generation_runs.py` (atomic batch, `before` recompute)
- `backend/app/models/document_revision.py`

### Generation pipeline

The main generation flow is:

```text
Planner
  -> Retrieval (simple or agentic, classifier → query-type weights)
  -> ContextCompiler (24k dynamic, `with_dynamic_rebalance`)
  -> Writer (`gateway.generate_for_role` writer/revision)
  -> 6 Validators (3 layers)
  -> Judge
  -> optional revision loop (max 2)
  -> GenerationRun / proposed state changes (structured `proposed_events` without `before`)
  -> explicit commit (`generation_runs.py`)
```

The orchestrator is `backend/app/core/agents/orchestrator.py:60`.

Important invariants:

- Keep generation logic out of API routers when it belongs in core services.
- Retrieval should use structured state before falling back to broad text retrieval when structured state already answers the question.
- Context compilation must respect the 24k `prompt_budget` (`compiler/service.py:5`: `instructions 2k | state 5k (canon+char+plot) + previous_scene 2k | retrieved 4k | style 3k | examples 5k | task 2k | constraints 2k`; dynamic rebalancer shifts unused budgets).
- High-severity (`continuity`/`world_rule`/`character`) validation failures must not be silently accepted; `medium`/`low` (`citation`/`style`/`state_transition`) are advisory (`validators.py:1`, `orchestrator.py:167`).
- Preserve execution logs (`generation_run_steps` per agent), `evidence`/`reasons`, `retrieval_snapshot`, `prompt_hash`, `model/provider/latency`, `token_usage`, `revision_count` in one traceable `GenerationRun` + `GET /generation_runs/{id}/trace`.
- `POST /generate` is idempotent 24h per `project_id` (`Idempotency-Key` header → 202 queued vs 200 sync, `sync=true` default) `api/generate.py:136`; `POST /generate?sync=false` enqueues via `core/jobs/interface.py:1` `BackgroundTasks`.

### Retrieval

`backend/app/core/retrieval/` contains conventional, evidence, hierarchical, graph, agentic, classifier.

Retrieval is evidence-oriented (`RetrievalEvidence{chunk,score,reasons,source,contradiction,rerank_score}` `service.py:28`) rather than unconditional top-k. Preserve:

- project isolation;
- query-type-aware ranking (`classifier.py:1` 7 types → `narrative 0.55/0.15`, `continuity 0.20/0.35`, `causal 0.30/0.40`, etc. `service.py:439`);
- retrieval evidence/reasons (`same_entity:Maria`, `via_event`, `via_graph_hop`, `via_document_link`, `via_seed_entity`, `via_relationship_hop`, `temporal_proximity`);
- document/entity/relationship boosts via full `entity→relationship→event→document→memory` hop `_full_graph_hop` `service.py:321` + reranker `service.py:275` (memory priority + entity/temporal boost − contradiction penalty);
- temporal filtering (`valid_from/valid_to` `chapter_1`, `at=chapter_10` → future penalty `-0.3*scale`);
- constrained agentic expansion based on observed project vocabulary (`agentic.py:24` max 3, proper-noun `>=2` fallback, `generate_for_role(validator)`).

### LLM gateway

Use `backend/app/core/llm/gateway.py` for provider access rather than calling an LLM SDK directly from feature code.

The gateway supports `TIER_MODELS` (`cheap`/`medium`/`large` → `ollama:llama3.1:8b`/`qwen2.5:32b` vs `openrouter:nvidia/nemotron-3.5-lightning:free` `gateway.py:228`), `ROLE_CONFIG` (`planner:cheap`, `writer:large`, `revision:medium`, `validator:cheap`, `research:medium`, `embeddings:768d` `gateway.py:234`), per-role overrides `OPENROUTER_*_MODEL` `config.py:45` via `_resolve_role_model` `gateway.py:262`, `generate_for_role` `gateway.py:330`, and explicit mock mode only. Observable `LLMResponse{requested_provider,actual_provider,fallback_reason,latency_ms,error}` hard-fails in production vs dev fallback `gateway.py:98`.

Be careful with configuration: API keys and provider URLs come from environment/configuration (`config.py:40` `tavily_api_key`, `openrouter_api_key`, `ollama_base_url`), not source code.

## API changes

API routers live in `backend/app/api/` (17 + `/health` `app/main.py:72`). Pydantic request/response models belong in `backend/app/schemas/`.

When changing an endpoint:

1. Update the schema if the request/response contract changes.
2. Update or add backend tests (`tests/integration/`, `tests/unit/test_tavily_provider.py`, `test_retrieval_quality.py`).
3. Update the frontend API client if the frontend consumes the endpoint (`frontend/src/api.ts` `BASE = VITE_API_URL || /api || localhost`).
4. Update docs when the public contract or workflow changes (`docs/ARCHITECTURE.md` §7).
5. Preserve existing response/error conventions unless a deliberate breaking change is required.

## Frontend development

The frontend is React + TypeScript + Vite + TipTap. Electron wraps the Vite app for desktop delivery.

From `frontend/`:

```bash
npm ci
npm run build                 # tsc && vite build → dist/ (488kB)
npm run lint
npm test                      # vitest run (37 tests)
npm run test:e2e             # playwright test (needs preview :4173 + backend :8000)
npm run test:all             # vitest + playwright
npm run electron:dev
npm run electron:build
```

Vite development server: `http://localhost:5173` (dev proxy `/api → localhost:8000` `vite.config.ts`); production `nginx.conf:1` `try_files` SPA + `/api/ → backend:8000`. Playwright uses Vite preview `http://localhost:4173`.

### Frontend rules

- Use `frontend/src/api.ts` for HTTP API calls rather than scattering fetch logic through components.
- Respect `VITE_API_URL` and the existing `/api` proxy behavior (`BASE = VITE_API_URL || (prod ? "/api" : "http://localhost:8000")`).
- Preserve TipTap/editor behavior (`src/components/Editor.tsx:1` StarterKit + Placeholder) and avoid replacing structured project concepts with generic chat UI.
- Keep Electron-only APIs behind the existing preload/IPC boundary (`electron/main.ts:1` `contextIsolation:true`).
- Follow strict TypeScript settings; `GenerationModal.tsx:4` must keep `GenerationResultData` typed (avoid `any`).
- Remove dead dependencies instead of adding state libraries without need (Zustand removed `package.json:27`).

## Testing and validation

Backend tests are in `backend/tests/` (181 pytest); benchmark tests are under `backend/benchmark/`; dedicated Tavily failure tests in `tests/unit/test_tavily_provider.py` / `tests/integration/test_research_errors.py`; retrieval quality fixtures in `tests/unit/test_retrieval_quality.py`; atomic transaction recovery in `tests/integration/test_generation_atomic.py`; book-analysis approve coverage in `tests/test_book_analysis.py`.

Frontend unit/component tests are under `frontend/src/__tests__/` (37 vitest); end-to-end tests are under `frontend/tests/e2e/` (9 Playwright).

For behavioral changes, add the closest appropriate test layer. Pay particular attention to existing hardening/freeze tests around:

- canon locking and proposed-vs-canonical state (`test_freeze_invariants.py:1`, `test_generation_atomic.py`);
- provenance (`ProvenanceModal.tsx:1`, `fact.provenance`);
- continuity and character consistency (`validators.py:1`, `test_validators.py`);
- world rules and citation validation;
- retrieval isolation, stress (5k chunks `test_hardening.py:1`), and precision/recall/temporal quality (`test_retrieval_quality.py`);
- temporal relationships (`relationships.py:1`, `valid_from/to`);
- event replay/versioning/branching (`state.py:1`);
- generation-run convergence and explicit commit + `Idempotency-Key` + `DocumentRevision` atomicity;
- Tavily timeout/malformed/429 fallback (`research/providers/tavily.py:1`);
- pgvector presence/absence (`session.py:56`);
- export/import;
- full lifecycle Playwright coverage.

Prefer targeted tests first, then the relevant full suite (`python -m pytest tests -q` → 180; `npm test` is environment-dependent on a clean native Rollup install).

## Formatting and code quality

Backend Ruff configuration uses a 100-character line length. Preserve existing style and project structure.

Frontend uses ESLint, TypeScript, Vitest, and Playwright as configured by `package.json` and Vite/Playwright config files.

Do not add unrelated formatting churn to a feature change.

## Environment and secrets

Never commit or reproduce real secrets from `.env` files. Use `.env.example` for documented configuration ( `POSTGRES_PASSWORD`, `OPENROUTER_API_KEY`, `TAVILY_API_KEY`, `DATABASE_URL`, `VITE_API_URL`).

The repository currently contains development/runtime artifacts in the provided archive, including `.env` files, a SQLite database, Python caches, and `frontend/node_modules`. Treat these as local/generated artifacts, not source-of-truth inputs. CI masks secrets via `::add-mask` and hard-fails if `OPENROUTER_API_KEY`/`TAVILY_API_KEY` are missing in `production` environment (`.github/workflows/ci.yml:1`).

`.env` is excluded via `.gitignore:6` (`pgdata/`, `dist/`, `node_modules/`, `__pycache__/`, `.pytest_cache/`). If a real key was ever exposed, rotate both `OPENROUTER_API_KEY` and `POSTGRES_PASSWORD` (remove weak default `lfllme` `docker-compose.yml:44` → `POSTGRES_PASSWORD=${POSTGRES_PASSWORD}` required).

## Dependency and generated-file hygiene

Use the repository's lockfiles and package managers:

- Python: `backend/requirements.txt`
- Node: `frontend/package-lock.json` with `npm ci`

Do not commit `node_modules/`, `__pycache__/`, `.pytest_cache/`, build output, local databases, or other generated artifacts.

## When making architectural changes

Before introducing a new abstraction, check whether the existing architecture already has a natural home for it. LFLLME deliberately separates:

- API transport from core business logic;
- LLM providers from orchestration;
- retrieval from context compilation;
- event storage from state projection;
- generation drafts from committed state;
- React UI from Electron process boundaries.

Architectural changes should preserve these boundaries unless the task explicitly calls for changing them.

## Known implementation gaps

All previously listed gaps are now resolved:
- LLM-based L2 validator classification is integrated into `LLMValidator` (`validators.py:446`) with character knowledge constraints, citation checks, and unit tests (`tests/unit/test_validator_l2.py`).
- Retrieval full hop `service.py:321`, `document_links` `via_document_link` `service.py:439`, role-specific model overrides `gateway.py:262`/`config.py:45`, Tavily real search `research/providers/tavily.py:1`; mock only when explicitly selected, Zustand removed, `vector_enabled` auto-detect `main.py:14`.

Address gaps deliberately with tests and documentation when a task targets them.

## Working style for agents

1. Read `LFLLME.txt`, relevant architecture docs, and local source before changing behavior; search for existing helpers before introducing abstractions.
2. Make the smallest coherent change that preserves the invariants above and add/update tests with the change.
3. Run targeted validation then the broader suite (`pytest tests -q`, `vitest run`, `tsc && vite build`), and review the diff for unintended files, secrets, caches, or churn.
4. State what changed and exactly what validation was run in the final report, including any tooling/environment limitations.

Skills provide specialized instructions and workflows for specific tasks.
Use the skill tool to load a skill when a task matches its description.
