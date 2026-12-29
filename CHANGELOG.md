# Changelog — LFLLME

> Architecture history moved from `docs/ARCHITECTURE.md` (which now describes only the current system).

## Phase 1 — Event Authority
- Added `EventType` enum (`FACT_CREATED`, `USER_CHANGED_FACT`, `USER_LOCKED_FACT`, etc.) in `backend/app/models/event.py`
- New `backend/app/core/projection/service.py` — `append_event_and_project` (single write path)
- `POST /events` now projects via `StateTransitionService.apply_event`
- `PATCH /facts`, `/lock`, `/unlock` now emit `USER_*` events before mutation (audit trail)
- Branching `ProjectVersion` derived from `event_cursor`, not snapshot JSON

## Phase 2 — Evidence Retrieval & Graph
- Added `RetrievalEvidence{chunk, score, reasons, source}` and `search_with_evidence` (reasons: `semantic_similarity`, `same_entity:Maria`, `via_document_link`)
- New `graph_traversal_search` blends vector + document_links + entity graph + temporal filtering
- Added `document_links` to retrieval boost (`via_document_link`, `via_entity_graph`)
- Agentic retrieval constrained to observed entities/topics only, proper-noun safety fallback

## Phase 3 — Structured Generation & Validators
- `GenerationResult` now `proposed_events/facts_used/entities_used/evidence/warnings` (structured `TRUST_CHANGED` etc.)
- Added `StateTransitionValidator` (Layer 3 graph/state) alongside 5 existing validators (now 6 total, 3 layers)
- `ContinuityValidator` Layer 1 deterministic: locked `max_*`, premature reveal, unknown entity
- Benchmark 7 metrics + 6 hard gates (`locked_fact_violation_rate ==0`, `premature_reveal_rate ==0`, `provenance_coverage >=0.8` etc.)

## Phase 4 — Dynamic Budget & Model Capabilities
- Unified `max_context_tokens` 20k → 24k `MAX_PROMPT_TOKENS` (was 20k + 2k task + 1k constraints = 23k inconsistency)
- `BudgetAllocation` now 10 fields (`canon`, `character_state`, `plot`, `previous_scene` 2k, `retrieved` 4k, `style` 3k, `examples` 5k, `instructions` 2k, `task` 2k, `constraints` 2k) + `with_dynamic_rebalance`
- `LLMGateway` `ROLE_CONFIG` (planner/cheap, writer/large, revision/medium, validator/cheap) + `generate_for_role` + real OpenRouter embeddings (`openai/text-embedding-3-small`) before mock fallback

## Phase 5 — Production Hardening
- CORS `allow_origins=["*"]` → env-driven `CORS_ORIGINS` (`backend/app/config.py` + `main.py`)
- Frontend `api.ts` `BASE = VITE_API_URL || (prod "/api" : localhost)` + `vite.config.ts` proxy `/api → localhost:8000` + `nginx.conf` prod proxy `/api/ → backend:8000`; 4 components now import `API_BASE` instead of hardcoding
- `entrypoint.sh` dev allows `create_all` fallback, prod `ENV=production` fails hard on migration

## Second-Order Hardening (current)
- **Book Analysis / Build Project**: `book_analyses` table + `POST /projects/{id}/book-analysis` (202 async, `max_chunks` honored) → evidence-backed proposals → `POST .../approve` with typed events (`entity_created`, `fact_created`, `relationship_changed`, `scene_created`, `generated_proposal_accepted`); `422` on out-of-range indexes and locked-fact conflicts; facts created as `proposed`, never silently canonical
- **Import hardening**: `export.py` file-parse failures log via module `logger` (no more `NameError`); ingestion indexes source only, canon requires the analysis step
- **GenerationRun** reproducibility: `generation_runs` + `generation_run_steps` tables, `prompt_hash`, `state_hash`, `retrieval_snapshot`, `model_version`, `compiler_version`
- Job abstraction `core/jobs/interface.py` (`BackgroundTasks` v1, `arq+Redis` v2 ready, worker independent)
- All mutable state dual-write: `documents`, `entities`, `relationships` now emit `DOCUMENT_CREATED`, `ENTITY_CREATED`, `RELATIONSHIP_CHANGED` events
- Atomic commit `POST /generation_runs/{id}/commit` — validates whole batch against authoritative `before` (LLM `before` ignored), all-or-nothing transaction
- Query-type aware retrieval (`classifier.py` heuristic returning `{type, confidence, signals}` → narrative 0.55/0.15, continuity 0.20/0.35 etc.) + lineage `via_query`
- `model_context_limit` (32768) vs `prompt_budget` (24000) vs `reserved_output` (8192) distinction
- Research provenance `source_url/title/published_at/retrieved_at/evidence_span`
- Docs: `ARCHITECTURE.md` now current-state only; glossary fixed 20k→24k; `USER_GUIDE.md` budget updated

