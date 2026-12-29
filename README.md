# LFLLME — Long-Form LLM Engine

IDE-like environment for long-form writing (novels, essays, papers, screenplays) that treats a document as a **versioned project with canonical state**, not a token stream.

## Try the sample on Windows

Install Python 3.13 and Node.js 20.19 or later. Run these commands from the repository root in PowerShell.

```powershell
py -3.13 -m venv .venv
& .venv/Scripts/python.exe -m pip install -r backend/requirements.txt
npm.cmd --prefix frontend ci
& .venv/Scripts/python.exe scripts/portfolio-demo.py --open
```

Select **Demo Novel** and open the kitchen scene. Inspect the locked facts under **Canon Facts**, then use **Write next scene** to create a draft for review. The demo uses an isolated SQLite database and scripted model output. Each run starts with fictional sample data and discards it when you stop the demo. Use `--check` in place of `--open` to verify the sample workflow and stop automatically.

The [synthetic retrieval benchmark](backend/tests/fixtures/golden/README.md) passed 21 of 25 cases in a local in-memory run (recall@5 0.84, MRR 0.68). The misses were two temporal cases and two contradiction cases.

> Spec: `LFLLME.txt` (60 sections) • Principles: `LLM = engine, Project State = truth, Context Compiler = bridge`

## Architecture Highlights
- **Project State** as source of truth: `Document` hierarchy (Project → Act → Chapter → Scene → Paragraph), `Canon` facts with provenance, `Entities`, `Relationships` + temporal graph, `Timeline`, `Plot` (open threads), `Style` profile.
- **Memory**: hierarchical + vector (pgvector / nomic-embed-text via Ollama) + filtered retrieval (not top-k).
- **Context Compiler** with token budget (24k unified, `model_context_limit 32768`/`reserved_output 8192`) — optimizer, not RAG (`backend/app/core/compiler/service.py:5` dynamic rebalancer).
- **Agent pipeline**: `Planner → Retriever (classifier→graph hop) → Compiler → Writer (`generate_for_role` writer:large `gateway.py:262`) → Validators (Continuity/WorldRule/Character + Citation/Style/StateTransition 6, 3 layers, max_iterations 2) → Judge → Revision → State Update` + `GenerationRun` explicit commit `generation_runs.py:139`. Every generated fact is `proposed` until validated.
- **Cost routing**: cheap/medium/large tiers → Ollama (`qwen2.5:32b`/`llama3.1:8b`) / OpenRouter (`nvidia/nemotron-3.5-lightning:free`) + per-role `OPENROUTER_*_MODEL` `config.py:45` via `generate_for_role` `gateway.py:262`, explicit mock mode only.

## Stack (per user choices)
- **Backend**: FastAPI + SQLAlchemy 2 + Pydantic v2 + Postgres+pgvector (Docker, sqlite+StaticPool for tests) + Alembic
- **Frontend**: Electron + Vite + React + TipTap (normal text editor, not IDE/Mono)
- **LLM**: OpenRouter (`nemotron-3.5-lightning:free` + `nemotron-3-embed-1b:free` 2048d) + Ollama local (`nomic-embed-text` 768d fallback, `llama3.1:8b`/`qwen2.5:32b`) + Tavily research via gateway, all-docker real (no mock in production `ENV=production`)
- **Tests**: backend unit and integration tests, frontend Vitest and Playwright coverage.

## Repo Layout
```
backend/app/{api(17),core/{agents,compiler,llm,retrieval/classifier,transition,projection,jobs,research/providers},models(13),schemas(11),db}
backend/tests/{unit,integration} + benchmark/
backend/benchmark/{metrics.py,runner.py}
backend/alembic/ (single Alembic head) + scripts/seed.py
frontend/src/{components/{Editor,Outline,Inspector,BranchPanel,ImportPanel,BenchmarkPanel,ProvenanceModal,GenerationModal,RelationshipGraph},main.tsx,App.tsx,api.ts}
frontend/electron/{main.ts,preload.ts}
frontend/tests/e2e/{smoke,editor,backend-integrated}
docker-compose.yml + backend/lfllme.db (dev)
LFLLME.txt
```

## Quickstart

### Backend (no Docker needed for tests)
```powershell
cd backend
pip install -r requirements.txt
alembic upgrade head          # creates lfllme.db
python scripts/seed.py        # Demo Novel
python -m pytest tests -q
python -m benchmark.runner    # synthetic small/medium/large
uvicorn app.main:app --reload --app-dir backend  # http://localhost:8000  /health /docs
```

### With Docker (Postgres + Ollama)
```powershell
docker compose up -d db ollama
docker exec ollama ollama pull nomic-embed-text
docker exec -it lfllme-ollama-1 ollama pull llama3.1:8b
$env:DATABASE_URL="postgresql+psycopg2://lfllme:lfllme@localhost:5432/lfllme"
uvicorn app.main:app --reload --app-dir backend
```

### Frontend (Electron + Vite + TipTap)
```powershell
cd frontend
& "C:\Program Files\nodejs\npm.cmd" install
& "C:\Program Files\nodejs\npm.cmd" run dev              # Vite :5173
& "C:\Program Files\nodejs\npm.cmd" run preview          # preview :4173 (used by Playwright)
npx.cmd vitest run
npx.cmd playwright test
& "C:\Program Files\nodejs\npm.cmd" run electron:dev     # Electron wrapping Vite
& "C:\Program Files\nodejs\npm.cmd" run build            # 465 kB
& "C:\Program Files\nodejs\npm.cmd" run electron:build  # nsis/dmg/AppImage via electron-builder
```

## API Surface
- `POST /projects`, `GET /projects`, `GET /projects/{id}` + `GET /projects/{id}/state` + `POST /projects/{id}/replay` (event sourcing `LFLLME.txt:1218`)
- `POST /documents` (hierarchical + `DocumentRevision` `document_revision.py:1`), `GET /documents?project_id=`, `GET /documents/{id}`
- `POST /entities`, `GET /entities?project_id=`
- `POST /facts`, `GET /facts?project_id=&status=`, `PATCH /facts/{id}`, `POST /facts/{id}/lock|unlock` (canon locking 409)
- `POST /memories`, `POST /memories/search` (filtered + vector/keyword + evidence `reasons` + graph hop `via_event`) + agentic `use_agentic=true` `LFLLME.txt:746`
- `POST /generate` (full pipeline `Planner→Retriever→Compiler→Writer→Validators(6,3 layers)→Judge` with `Idempotency-Key` 24h → `202 queued` vs `200 sync` `generate.py:136`, `WorldRule` `LFLLME.txt:986` + `Citation` `LFLLME.txt:962`)
- `GET /generation_runs?project_id`, `GET /generation_runs/{id}`, `GET /generation_runs/{id}/steps`, `GET /generation_runs/{id}/trace` (observability `generation_runs.py:44`), `POST /generation_runs/{id}/commit` (atomic `Event+DocumentRevision` `generation_runs.py:139`)
- `POST /research` (`Tavily` `providers/tavily.py:1`; explicit mock mode only, timeout/429), `GET /research?project_id`
- `POST /styles`, `GET /styles/{project_id}`, `PUT /styles/{project_id}`, `POST /styles/{id}/analyze`
- `POST /versions`, `GET /versions?project_id=&branch=`, `GET /versions/branch/{pid}/{branch}/head`
- `POST /relationships`, `GET /relationships?at=chapter_12` (temporal `LFLLME.txt:402`), `GET /relationships/graph?depth=&at=` (via `RelationshipGraph.tsx:1`)
- `POST /events`, `GET /events?project_id=&type=`
- `POST /benchmark/run`, `GET /benchmark/results`, `POST /benchmark/stress/retrieval` (`LFLLME.txt:1060`)
- `GET /projects/{id}/export?format=json|md` + `POST /projects/{id}/import` + `GET /health` (`vector_enabled`, `actual_provider` `main.py:72`)

## Key Invariants Tested (143)
- **Canon**: locking `409`, proposed anti-pollution `LFLLME.txt:1599`, provenance `LFLLME.txt:232`
- **Validators**: continuity age, character knowledge `LFLLME.txt:494`, style drift `LFLLME.txt:534`, **world rule** `teleport/magic` `LFLLME.txt:986`, **citation** `LFLLME.txt:962`
- **Orchestrator**: convergence `max_iterations` `LFLLME.txt:1311`, agentic retrieval `LFLLME.txt:746` vs simple, execution_log
- **Retrieval**: isolation, filtered `LFLLME.txt:368`, hierarchical `LFLLME.txt:310`, **500-chunk stress** `LFLLME.txt:1105`, agentic expansion
- **Versioning/Branching** `LFLLME.txt:871` `LFLLME.txt:886`, **Event sourcing** `LFLLME.txt:1218` + replay `up_to=chapter_10`
- **State**: `GET /projects/{id}/state` stats, transitions `trust 0.8→0.2` `LFLLME.txt:850` + replay `transition.py:82` + atomic commit `generation_runs.py:139`
- **Benchmark**: metrics `LFLLME.txt:1060` + synthetic `small/medium/large` + stress `latency_ms`
- **Export**: JSON/Markdown with hierarchy + locked facts, Playwright E2E `full lifecycle` + `LFLLME` exact-match + `Outline` live fallback

## V2/V3 already in this build
Graph temporal `valid_from/to` + `GET /graph?at=`, Agentic iterative (max 3), Event folding, Benchmark harness, World/Citation validators, Export, Electron IPC `frontend/electron/main.ts:1`.

## Documentation
- **[User Guide](docs/USER_GUIDE.md)** — Writer-facing manual: concepts, UI tour, workflows, troubleshooting
- **[Architecture Guide](docs/ARCHITECTURE.md)** — Developer deep-dive: system design, data model, API contracts, agent pipeline, deployment

## Analyze an Imported Book

After importing a TXT, MD, DOCX, PDF, or EPUB source, open **Analyze Book / Build Project** in the Inspector and select the imported chapter/source. LFLLME sends the source text to the configured real LLM in bounded passes and produces reviewable proposals for entities, facts, relationships, timeline events, style, and character knowledge boundaries. Nothing is promoted to canon automatically: review the evidence-backed proposals and click **Apply selected proposals** to commit the approved subset.

Book analysis requires a real LLM provider (OpenRouter or Ollama); it never falls back to the deterministic mock provider.

### Supported source import formats

LFLLME can import source material as TXT, Markdown (MD), DOCX, PDF, EPUB, HTML/HTM, and CSV. HTML import extracts readable page text and ignores scripts/styles. CSV import keeps column names attached to each row value so facts remain understandable during retrieval. Project JSON is a separate project-transfer format, not a book/source document. Scanned PDFs may require the optional OCR dependencies to be installed.

## License

[MIT](LICENSE)
