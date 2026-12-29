# User Guide — LFLLME

> Companion: [Architecture](./ARCHITECTURE.md) | App: http://localhost:3000 (prod `nginx:80` via `docker-compose.yml:60`) | Dev: http://localhost:5173 (Vite) | API Docs: http://localhost:8000/docs | Health: `/health` returns `{vector_enabled, actual_provider}` `backend/app/main.py:72`

---

## Table of Contents

- [1. What LFLLME Is](#1-what-lfllme-is)
- [2. Quick Start](#2-quick-start)
- [3. Core Concepts](#3-core-concepts)
- [4. UI Tour](#4-ui-tour)
- [5. Workflows](#5-workflows)
- [6. Working with Long Documents](#6-working-with-long-documents)
- [7. LLM & Cost Controls](#7-llm--cost-controls)
- [8. Benchmark & Health](#8-benchmark--health)
- [9. Troubleshooting](#9-troubleshooting)
- [10. Tips for Writers](#10-tips-for-writers)
- [11. FAQ](#11-faq)

---

## 1. What LFLLME Is

LFLLME is an **IDE for long-form writing** — novels, essays, academic papers, screenplays. It treats your project as a structured, versioned database rather than a flat document.

**The 60-second mental model:**

```
You write in the Editor (center) ─────────────────────────────┐
                                                              │
  The system tracks your Canon (facts) ◄──────────────────────┘
  on the right and your Outline (structure)
  on the left.

  When you click "Write next scene", the LLM (via `POST /generate` `backend/app/api/generate.py:136` with `Idempotency-Key` 24h → `202 queued` `?sync=false` vs `200 sync` `?sync=true`):
  1. Plans the scene (characters, goals, constraints)
  2. Classifies query (7 types `retrieval/classifier.py:1` → `narrative 0.55/0.15`, `continuity 0.20/0.35`) and retrieves relevant context with `RetrievalEvidence{chunk,score,reasons,source,contradiction,rerank_score}` `service.py:28` (reasons `same_entity:Maria`, `via_event`, `via_graph_hop`, `via_document_link`)
  3. Compiles a prompt within a 24,000-token budget (`model_context_limit 32768/reserved_output 8192`, dynamic rebalancer `compiler/service.py:5`)
  4. Writes via `generate_for_role` (`writer:large` `gateway.py:262`, `revision:medium`) draft + structured `proposed_events` without `before` (server recomputes `authoritative_before`)
  5. Validates in 3 layers: deterministic `Continuity/WorldRule` → `high` blocks, semantic `Character` → `high`, graph `StateTransition` → `medium` advisory + `Citation/Style` (`validators.py:1`, 6 total)
  6. Revises if needed (max 2, only `high` blocks) → `GenerationRun` (`draft_status`/`state_status`/`prompt_hash`/`retrieval_snapshot` `models/generation_run.py:12`)
  7. Returns draft + `evidence` + `run_id`; UI shows `DraftArtifact` checklist (`GenerationModal.tsx:239`) — commit via `POST /generation_runs/{id}/commit` atomically `Events(payload.after) + DocumentRevision + head_revision_id` `generation_runs.py:139` (no silent `Document.content` overwrite)
```

**Key difference from ChatGPT / Claude chat:**
- LFLLME knows your entire project state (facts, characters, timeline).
- It validates generated text against your rules (e.g., "Marco is 34" — if the draft says 35, it flags it).
- It versions your work like Git — you can branch, snapshot, and replay state.

---

## 2. Quick Start

### Prerequisites

- **Docker Desktop** (recommended) or Python 3.13 + Node 20
- An **OpenRouter API key** (free tier available at https://openrouter.ai)

### Steps

1. **Clone and configure:**
   ```bash
   cp .env.example .env
   # Edit .env — set OPENROUTER_API_KEY=sk-or-v1-...
   ```

2. **Start the app:**
   ```bash
   docker compose --profile web up -d --build
   ```

3. **Open in browser:**
   - **Frontend (IDE):** http://localhost:3000
   - **API docs (Swagger):** http://localhost:8000/docs
   - **Health check:** http://localhost:8000/health

4. **Create your first project:**
   - Click **+ New Project** in the header
   - Name it (e.g., "My Novel") and it appears in the project selector

5. **Seed demo data** (optional — to see how it looks):
   ```bash
   docker compose exec backend python scripts/seed.py
   ```
   This creates a "Demo Novel" with characters (Marco, Maria, Elena, Veyra), canon facts, and a style profile.

### Without Docker

```bash
# Terminal 1 — Backend
cd backend
pip install -r requirements.txt
alembic upgrade head              # single Alembic head (via `backend/alembic/versions/`)
uvicorn app.main:app --reload --port 8000   # vector auto-detect `SELECT 1 FROM pg_extension WHERE extname='vector'` `backend/app/db/session.py:56` (explicit `VECTOR_ENABLED` overrides)

# Terminal 2 — Frontend
cd frontend
npm install
npm run dev
```

Frontend runs on http://localhost:5173, backend on http://localhost:8000.

---

## 3. Core Concepts

### Project

A writing project — a novel, essay, paper, or screenplay. Each project contains:

- **Documents** — the text (organized in a tree)
- **Entities** — characters, locations, organizations
- **Facts** — the canon (things that are true in your story)
- **Relationships** — how entities connect (e.g., "Marco distrusts Maria")
- **Events** — timeline entries that change state
- **Memories** — searchable text chunks for context retrieval
- **Style Profile** — your voice, POV, tense, sentence rhythm
- **Versions** — snapshots of your project at a point in time

### Document Tree

Your text is organized hierarchically:

```
Project
├── Act 1
│   ├── Chapter 1
│   │   ├── Scene 1 (paragraph content)
│   │   ├── Scene 2
│   │   └── Scene 3
│   └── Chapter 2
│       └── ...
└── Act 2
    └── ...
```

Each node has a `type` (outline, act, chapter, scene, paragraph), a `position` (ordering), and optional `content`. The **Outline** panel on the left shows this tree.

### Canon Facts

Facts are the source of truth for your story. They have:

- **Status:** `canonical` (established truth), `proposed` (suggested, not confirmed), `uncertain`, `rejected`, `deprecated`
- **Confidence:** 0.0–1.0
- **Provenance:** Where did this fact come from? (which event, document, extraction)
- **Locked:** Once a fact is locked, it **cannot be modified** — the system will reject attempts to change it

**Example facts:**
| Key | Value | Status | Locked |
|-----|-------|--------|--------|
| `age` | 34 | canonical | Yes |
| `trusts_Maria` | 0.8 | canonical | No |
| `killer` | "unknown" | canonical | Yes |
| `magic_rule` | "requires line-of-sight" | canonical | No |

### Entities

Characters, locations, organizations, objects, concepts. Each entity has a `profile` (JSON) with attributes like personality, values, goals.

**Example:**
- **Marco** — character, age 34, detective, trusts Maria 0.8
- **Maria** — character, age 28, informant, hides Elena's death
- **Veyra** — location, ancient city in the mountains

### Relationships (Temporal Graph)

Relationships have `valid_from` and `valid_to` (chapter markers):

```
Marco --distrusts--> Maria (from chapter_1 to chapter_12)
Marco --trusts--> Maria (from chapter_13 onward)
```

The **Inspector** panel shows current relationships. The API supports temporal queries (e.g., "show relationships at chapter 5").

### Events

Events are timeline entries that change state. They have `effects` — a dictionary of key→value changes:

```json
{
  "type": "relationship_changed",
  "timestamp": "chapter_12",
  "effects": {
    "trust_Maria": {"before": 0.8, "after": 0.2}
  }
}
```

When you **replay** events, the system applies these effects to canonical facts — this is how state evolves.

### Memories

Searchable text chunks for context retrieval. Six types with different retrieval weights:

| Type | Weight | When Used |
|------|--------|-----------|
| Working | 1.3 | Current scene context |
| Episodic | 1.2 | Scene/chapter summaries |
| Semantic | 1.1 | General knowledge |
| Entity | 1.1 | Character/location details |
| Raw | 1.0 | Unprocessed text |
| Procedural | 1.0 | How-to knowledge |

When you click "Write next scene", the system searches your memories to find relevant context.

### Style Profile

Your writing voice — POV, tense, average sentence length, lexical diversity. The system uses this to detect style drift in generated text.

**Example:** `close third person, past tense, avg 14 words/sentence`

### Versions & Branches

Snapshots of your entire project state. Like Git:

- **main** — the primary branch
- **branch-A** — experimental rewrites
- Each version has a `version_number` (auto-increment per branch) and a `snapshot` (full project state)

---

## 4. UI Tour

The manuscript sits between the outline and inspector. The workspace toolbar
can hide either sidebar or switch to Focus mode. On narrow screens the two
sidebars open as drawers, so the manuscript keeps its full width.

Select a scene and give it a directive above the editor. Draft review compares
the proposal with the current scene and shows continuity flags and optional
canon changes. **Insert text at cursor** edits the open scene through normal
autosave. **Replace scene** creates a revision of the draft's target.
**Apply selected canon only** leaves the prose as it is. Select any canon
changes you want applied, and acknowledge flagged drafts before applying them.
**Generation history** reopens completed requests and checks the status of
requests that are still running.

The save indicator sits next to the scene title. If a save fails, use
**Retry saves**. The editor keeps the unsaved text available for recovery
while the workspace is open.

### Local Qwen from ChatPG

Start ChatPG's KoboldCpp server with its Qwen2.5 7B GGUF. Run the LFLLME backend
on the same host and open **Settings**. Under **Local Qwen through ChatPG**,
test the loopback address, choose the roles Qwen should handle, and save.
Start with **Outline planning** and **Continuity checks**. Use **Scene
drafting** or **Scene revision** to try Qwen on prose with a smaller,
server-specific context budget. The default provider handles unselected roles
and embeddings. Runtime settings last until the backend restarts. To keep them
across restarts, set the `KOBOLDCPP_*` environment variables in the backend's
environment.

### Workspace controls

- Use the project selector to switch between manuscripts. **New Project** asks for a name.
- The outline lists chapters and scenes. Selecting an item opens that document in the editor.
- The editor supports headings, bold, italics, and lists. The bottom of the manuscript shows the word count and revision history.
- The inspector contains entities, canon facts and provenance, relationships, style, branches, import, and diagnostics.
- The **Project actions** menu contains Markdown export, JSON export, and project deletion.
- The header shows the default provider, connection status, model settings, and theme controls.

---

## 5. Workflows

### 5.1 Create a Project

1. Click **+ New Project** in the header
2. Enter a name (e.g., "The Veyra Conspiracy")
3. The project is created with type "novel" (default)
4. It appears in the project selector — switch to it

### 5.2 Build an Outline

Use the API to generate a multi-chapter outline:

1. Open Swagger at http://localhost:8000/docs
2. `POST /projects/{your-project-id}/outline` with:
   ```json
   {
     "target_chapters": 10,
     "premise": "A detective investigates a murder in an ancient city",
     "open_threads": ["Who killed Elena?", "What is Veyra hiding?"],
     "constraints": ["Do not reveal killer before chapter 8"],
     "persist": true
   }
   ```
3. The system creates chapters and 3 scenes per chapter in your Outline panel

### 5.3 Write a Scene (via `GenerationModal.tsx:239` + `POST /generate` `generate.py:136`)

`Generate` is idempotent 24h per `project_id` (`Idempotency-Key` header). `?sync=true` (default) → `200` with `draft/scene_plan/validations[6]/execution_log/proposed_events/evidence/run_id/prompt_hash`; `?sync=false` → `202 queued` via `BackgroundTasks` `jobs/interface.py:1` (v2 `arq+Redis` ready). `Writer` uses `generate_for_role(writer:large, revision:medium)` `gateway.py:262`.

1. Select a scene in the **Outline** panel
2. In **Scene directive**, describe what the scene should accomplish.
   ```
   Write scene where Marco confronts Maria about Elena's death.
   Show his internal conflict — he trusts her but the evidence points her way.
   ```
3. Click **Write next scene** (or use the API: `POST /generate`)
4. The system:
   - Plans the scene (characters, goals, constraints)
   - Retrieves relevant memories (Marco's trust level, Elena's death facts)
   - Compiles a prompt with your canon, style, and context
   - Generates a draft
   - Validates it against your rules
   - Returns the result

### 5.4 Review validation results and apply a draft

Draft review shows text changes, validation findings, and proposed canon
changes. Confirm any changes you want to apply. A replacement compares the
target's revision against the generation snapshot. If the scene has changed,
you can review the latest version, regenerate, or explicitly approve a
replacement. The server rejects edits to locked facts even when an override
was given for a stale or flagged draft.

The commit API accepts `selected_event_indexes` (an empty array selects no
canon changes), `apply_draft`, and `allow_flagged`. Canon events and document
revisions selected in the same commit are saved in one transaction. Run
details are available through `GET /generation_runs/{id}/trace`.
After generation, the response includes validation results:

```json
{
  "accepted": true,
  "iterations": 1,
  "validations": [
    {"type": "continuity", "success": true, "violations": []},
    {"type": "character", "success": true, "violations": []},
    {"type": "style", "success": true, "violations": [
      {"severity": "low", "message": "Sentence length drift: 18.2 vs canonical 14.0"}
    ]}
  ]
}
```

- **accepted: true** — no high-severity violations
- **accepted: false** — high-severity violations remain (check `execution_log`)
- **Low/medium violations** are advisory — they won't block the draft

### 5.5 Lock Canon Facts

When a fact is established and should never change:

1. Open Swagger: `POST /facts/{fact-id}/lock`
2. The fact becomes `is_locked: true`
3. Any attempt to modify it via `PATCH /facts/{id}` returns **409 Conflict**

**When to lock:**
- Character ages, birthdates
- Death dates
- Critical plot points (e.g., "the killer is X")
- World rules (e.g., "magic requires sacrifice")

**When NOT to lock:**
- Trust levels (these evolve)
- Locations (characters move)
- Temporary states

### 5.6 Evolve State with Events

Instead of editing facts directly, use events to change state:

1. `POST /events` with effects:
   ```json
   {
     "project_id": "...",
     "type": "relationship_changed",
     "timestamp": "chapter_12",
     "participants": ["entity-marco-id", "entity-maria-id"],
     "effects": {
       "trust_Maria": {"before": 0.8, "after": 0.2}
     }
   }
   ```
2. The system creates/updates the canonical fact automatically
3. You can **replay** events to reconstruct state at any point:
   - `POST /projects/{id}/replay` with `{"up_to": "chapter_12"}`

### 5.7 Branch & Version

1. Create a version snapshot: `POST /versions` with `{"project_id": "...", "branch": "main", "message": "End of draft 1"}`
2. Create an experimental branch: `POST /versions` with `{"branch": "dark-ending", "message": "What if Maria is the killer?"}`
3. View branch history: `GET /versions?project_id=...&branch=dark-ending`
4. Get branch head: `GET /versions/branch/{project_id}/dark-ending/head`

### 5.8 Import/Export

**Export:**
- Click **Export MD** in the footer — downloads Markdown with document hierarchy, entities, and canon facts
- Click **Export JSON** — downloads full project as JSON (all tables)

**Import:**
- Click **Import** in the Inspector panel
- Select a `.json` file (previously exported), or a source file (`.txt/.md/.docx/.pdf/.epub`) for book import
- JSON imports remap all IDs to preserve hierarchy; book imports create chapter → scene → paragraph plus searchable chunks without inventing canon
- Outline and Inspector refresh in place via `importKey` (no page reload)

### 5.11 Book Analysis / Build Project

Turn imported source text into reviewed project state (proposal only until you approve):

1. In the Inspector, open **Analyze Book / Build Project**, pick a chapter/scene, click **Analyze source** (`POST /projects/{id}/book-analysis` → `202`, poll `GET /projects/{id}/book-analysis` until `ready_for_review`)
2. Review the summary plus checked Entities / Facts / Relationships / Timeline proposals (each carries exact evidence quotes)
3. Click **Apply selected proposals** — out-of-range indexes are rejected (`422`), locked facts stay immutable (`422` on conflict), facts are created as `proposed`, and every approval appends a typed `Event` (`entity_created`, `fact_created`, `relationship_changed`, `scene_created`, `generated_proposal_accepted` for style/knowledge boundaries)
4. Style and knowledge boundaries are proposals too — they only land when you tick the boxes

### 5.9 Research Assistant

Ask the system to research a topic and create proposed facts:

`POST /research` with:
```json
{
  "project_id": "...",
  "query": "What are common detective story tropes in noir fiction?"
}
```

The system returns:
- Findings with claims, evidence, and sources
- Proposed facts (status: `proposed`) — review and lock if valid
- Semantic memory chunks for future retrieval

### 5.10 Style Drift Check

Analyze a draft against your style profile:

`POST /styles/{project_id}/analyze` with:
```json
{
  "draft": "The detective walked slowly through the rain-soaked streets..."
}
```

Returns:
- Average sentence length vs canonical
- Drift severity (low/medium/high)
- Metrics breakdown

---

## 6. Working with Long Documents

### How Context Retrieval Works

When you write a scene, the system doesn't send your entire novel to the LLM. Instead (writer voice: your canon stays in DB, not in prompt):

1. **Filtered search** `service.py:79` — finds relevant memories by `type`, `chapter_id`, `scene_id`, or `entity` before ranking (project-isolated `LFLLME.txt:368`)
2. **Query-type classification** `classifier.py:1` 7 types `narrative 0.55/0.15` vs `continuity 0.20/0.35` vs `causal 0.30/0.40` → type-aware `vector/graph/temporal/entity/links` weights `service.py:439`
3. **Evidence-oriented** `search_with_evidence` `service.py:140` → `reasons` not just score; `hierarchical_search` `service.py:122` working `1.3>episodic 1.2>semantic 1.1`
4. **Graph hop** `_full_graph_hop` `service.py:321` `entity→relationship→event→document→memory` with boosts `via_event 0.25`, `via_graph_hop 0.20`, `via_document_link 0.15`, `via_seed_entity 0.15`
5. **Reranker** `service.py:275` `memory + entity/temporal − contradiction(0.5)` + **contradiction-aware** `service.py:200` `CONTRADICTORY/SUPERSEDED` + **temporal** `valid_from/to` `chapter_1` → `future -0.3`
6. **Budget compilation** `compiler/service.py:5` truncates each section to `24k` (`model_context_limit 32768/reserved_output 8192`)

### Token Budget Allocation — 24k unified (was 20k + 3k)

| Section | Tokens | What It Contains |
|---------|--------|------------------|
| Instructions (SYSTEM) | 2,000 | System prompt ("You are a writing assistant") |
| Canon | 1,000 | Canonical facts |
| Character State | 2,000 | Character profiles, knowledge constraints |
| Plot State | 1,000 | Current plot thread, chapter progress |
| Previous Scene | 2,000 | Summary of the last scene (was 4,000 — dynamically rebalanced) |
| Retrieved Context | 4,000 | Relevant memories (`RetrievalEvidence` `same_entity:Maria`, `via_event`, `via_graph_hop`, `via_document_link`, `temporal_proximity`) `service.py:28` (reranker `service.py:275` `memory_priority + entity/temporal boost − contradiction`) |
| Style Profile | 3,000 | Voice, POV, tense (was 2,000) |
| Style Examples | 5,000 | Canonical passages (was 4,000) |
| Current Task | 2,000 | Your scene request |
| Constraints | 2,000 | Rules + chapter limits (was 1,000) |
| **Total** | **24,000** | `MAX_PROMPT_TOKENS` — dynamic rebalancer shifts unused budgets (e.g., no relationships → + to retrieval) |

### Tips for Long Documents

- **Keep scenes focused** — each scene should have one clear goal
- **Use memories** — add important passages as memory chunks with `POST /memories`
- **Lock facts early** — prevents the system from contradicting established truth
- **Use hierarchical search** — the system prefers working/episodic memories over raw text
- **Monitor token usage** — check `usage.total` in the generation response

---

## 7. LLM & Cost Controls

### Provider Options

| Provider | Model | Cost | Setup |
|----------|-------|------|-------|
| **OpenRouter** | nvidia/nemotron-3.5-lightning:free | Free tier | Set `OPENROUTER_API_KEY` in `.env` |
| **Tavily** | web search `providers/tavily.py:1` | Free tier | Set `TAVILY_API_KEY` in `.env` (`RESEARCH_PROVIDER=tavily` → explicit mock mode only if missing, `TAVILY_BASE_URL`) |
| **Ollama** (local) | llama3.1:8b / nomic-embed-text | Free (local compute) | `docker compose --profile local-llm up -d` then pull models |
| **Mock** | Deterministic | Free | Default when no API key set |

### Tier Routing

The system uses three tiers for different tasks:

| Tier | Used For | Model (OpenRouter) | Role Override `config.py:45` `gateway.py:262` |
|------|----------|-------------------|-----------------------------------------------|
| `large` | First draft (`writer:large` `gateway.py:234`) | nvidia/nemotron-3.5-lightning:free | `OPENROUTER_WRITER_MODEL` |
| `medium` | Revisions (`revision:medium`), research, outline | nvidia/nemotron-3.5-lightning:free | `OPENROUTER_REVISION_MODEL` / `OPENROUTER_RESEARCH_MODEL` / `OPENROUTER_PLANNER_MODEL` |
| `cheap` | Query expansion (`validator:cheap` `agentic.py:24`), embeddings `768d` | nvidia/nemotron-3.5-lightning:free | `OPENROUTER_VALIDATOR_MODEL` / `OPENROUTER_EMBEDDING_MODEL` |
| | **Ollama** `qwen2.5:32b` for `large` vs `llama3.1:8b` other tiers `gateway.py:228` | | |

Gateway observable `LLMResponse{requested_provider,actual_provider,fallback_reason,latency_ms,error}` `gateway.py:11` hard-fails in `production` vs dev fallback `gateway.py:98`. `generate_for_role` `gateway.py:330` selects per-role model.

With the default config, all tiers use the same free model. To use different models:

```env
# .env
OPENROUTER_CHEAP_MODEL=nvidia/nemotron-3.5-lightning:free
OPENROUTER_MEDIUM_MODEL=anthropic/claude-3-haiku
OPENROUTER_LARGE_MODEL=anthropic/claude-3-sonnet
```

### Cost Monitoring

Each generation response includes token counts:

```json
{
  "tokens_in": 1234,
  "tokens_out": 567,
  "model": "nvidia/nemotron-3.5-lightning:free"
}
```

Monitor these to track usage and costs.

---

## 8. Benchmark & Health

### Health Check

```bash
curl http://localhost:8000/health
# {"status":"ok","service":"LFLLME","version":"0.1.0","env":"development","default_provider":"openrouter","actual_provider":"openrouter","provider_configured":true,"semantic_embeddings":true}  (`main.py:72` `vector_enabled` auto-detect `session.py:56`)
```

Or in the UI — the footer shows connection status.

### Run Benchmarks

Use the **BenchmarkPanel** in the Inspector, or the API:

`POST /benchmark/run` with:
```json
{
  "sizes": ["small", "medium"],
  "generations_per_size": 5
}
```

**Results include 7 metrics:**

| Metric | What It Measures |
|--------|------------------|
| `continuity_accuracy` | Factual consistency with canon |
| `character_consistency` | Personality adherence |
| `style_consistency` | Voice/tense adherence |
| `retrieval_recall` | Relevant context found |
| `context_efficiency` | Token budget utilization |
| `revision_rate` | How many iterations needed |
| `acceptance_rate` | Drafts accepted without revision |

**overall** = mean of all 7.

### Stress Test Retrieval

`POST /benchmark/stress/retrieval` with:
```json
{
  "project_id": "...",
  "query": "Marco's investigation",
  "top_k": 10
}
```

Returns latency, total chunks, and results with scores.

---

## 9. Troubleshooting

### Backend Won't Start

**Symptom:** `docker compose ps` shows backend restarting.

**Check:**
```bash
docker compose logs backend
```

**Common fixes:**
- **Database connection:** Ensure `db` service is healthy (`docker compose ps` shows "healthy")
- **Alembic migration:** `docker compose exec backend alembic upgrade head`
- **Missing API key:** If `LLM_DEFAULT_PROVIDER=openrouter` but no key, the backend reports a configuration error; it does not fall back to mock.

### Frontend Shows "Demo" Badge

**Symptom:** Outline panel shows "Demo content — backend offline".

**Fix:**
1. Check backend is running: `curl http://localhost:8000/health` (or `http://localhost:3000/api/health` via nginx)
2. If backend is on a different host/port, set `VITE_API_URL` in `.env` (e.g., `VITE_API_URL=https://api.example.com`) — `frontend/src/api.ts` now uses `VITE_API_URL || /api || localhost` (see `docs/ARCHITECTURE.md`)

### LLM Returns Mock Responses

**Symptom:** Generated text starts with `[MOCK:...]`.

**Fix:**
1. Set `OPENROUTER_API_KEY` in `.env`
2. Restart backend: `docker compose restart backend`
3. Verify: `curl http://localhost:8000/health` — should show provider info

### Import Fails

**Symptom:** Import panel shows "Error: ...".

**Check:**
- File must be valid JSON (previously exported from LFLLME)
- If importing into an existing project, set `overwrite: true` to replace data
- Check backend logs: `docker compose logs backend`

### Style Drift Warning

**Symptom:** Footer shows "⚠ Style drift".

**This is normal.** It means generated text deviates from your style profile. To fix:
1. Add more canonical style examples: `POST /styles/{project_id}` with `examples`
2. Run style analysis: `POST /styles/{project_id}/analyze` with a draft
3. Adjust your style profile if the canonical length is unrealistic

---

## 10. Tips for Writers

### Canon First

Before writing, establish your canon:
1. Create entities (characters, locations)
2. Add canonical facts (ages, relationships, rules)
3. Lock critical facts (death dates, plot twists)

This gives the LLM a solid foundation to build on.

### Lock Sparingly

Only lock facts that are **immutable**:
- Character birthdates, ages at story start
- Death dates (if known in advance)
- World rules (magic system, technology limits)
- Plot twists that must not be spoiled

Everything else (trust, location, mood) should evolve via events.

### Use Events, Not Manual Edits

Instead of editing facts directly:
1. Create an event with `effects` describing the change
2. Let the system apply the transition
3. This maintains provenance (who/what/when changed it)

### Branch Before Risky Rewrites

Before a major rewrite:
1. Create a version snapshot on `main`
2. Create a new branch (e.g., "dark-ending")
3. Make changes on the branch
4. If it works, merge back (manually or via import/export)

### Keep Style Examples

Add 3–5 canonical passages to your style profile. These are paragraphs that perfectly represent your voice. The system uses them to detect drift and guide generation.

### Use the Outline

Generate an outline before writing chapter-by-chapter. This gives the system structure and helps maintain pacing.

---

## 11. FAQ

### Is Electron required?

No. The web version (http://localhost:3000) works in any browser. Electron is for desktop packaging only.

### Where are my files?

- **Docker:** Data is in the `pgdata` Docker volume. Export to save externally.
- **Local dev:** SQLite file `backend/lfllme.db`. Copy it to back up.

### How do I change the LLM model?

Edit `.env`:
```env
OPENROUTER_LARGE_MODEL=anthropic/claude-3-sonnet
OPENROUTER_MEDIUM_MODEL=anthropic/claude-3-haiku
OPENROUTER_CHEAP_MODEL=nvidia/nemotron-3.5-lightning:free
```

Then restart: `docker compose restart backend`

### Can I use Ollama instead of OpenRouter?

Yes. Set up Ollama:
```bash
docker compose --profile local-llm up -d
docker exec ollama ollama pull nomic-embed-text
docker exec ollama ollama pull llama3.1:8b
```

Then in `.env`:
```env
LLM_DEFAULT_PROVIDER=ollama
OLLAMA_BASE_URL=http://ollama:11434
```

### How do I back up my project?

Export as JSON:
```bash
curl http://localhost:8000/projects/{project-id}/export?format=json > backup.json
```

Or click **Export JSON** in the UI footer.

### What if I need more than 24,000 tokens of context?

The 24k `prompt_budget` (`model_context_limit` 32768, `reserved_output` 8192) is per-generation. For very long documents:
1. Use hierarchical search (working > episodic > semantic)
2. Add relevant passages as memory chunks
3. Split scenes into smaller units
4. Use the outline to guide context selection

### How do I see the full prompt sent to the LLM?

Check the `compiled_prompt` field in the generation response. It shows the assembled prompt with all sections.

---

> **Next steps:** Read the [Architecture Guide](./ARCHITECTURE.md) for technical details, API contracts, and system internals.

### Supported source import formats

LFLLME can import source material as TXT, Markdown (MD), DOCX, PDF, EPUB, HTML/HTM, and CSV. HTML import extracts readable page text and ignores scripts/styles. CSV import keeps column names attached to each row value so facts remain understandable during retrieval. Project JSON is a separate project-transfer format, not a book/source document. Scanned PDFs may require the optional OCR dependencies to be installed.
