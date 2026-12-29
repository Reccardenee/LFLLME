# Real E2E: `docs/otranto.txt`

`docs/otranto.txt` is the canonical end-to-end fixture for a real project. It is
178 paragraphs (~44k characters).

## Real-provider setup

Use one real provider:

```bash
# OpenRouter
export LLM_DEFAULT_PROVIDER=openrouter
export OPENROUTER_API_KEY=...
export OPENROUTER_BASE_URL=https://openrouter.ai/api/v1

# or local Ollama
export LLM_DEFAULT_PROVIDER=ollama
export OLLAMA_BASE_URL=http://localhost:11434
```

Research is independent:

```bash
export RESEARCH_PROVIDER=tavily
export TAVILY_API_KEY=...
```

`mock` is explicit test/offline mode only. A missing real-provider key no longer
causes generated prose, search results, or embeddings to silently become
synthetic.

## Run the E2E

From the repository root:

```bash
uvicorn app.main:app --reload --app-dir backend --port 8000
python scripts/e2e_otranto.py
```

Add `--generate` to make one real LLM generation request after import/retrieval:

```bash
python scripts/e2e_otranto.py --generate
```

The script creates an isolated project, imports the book asynchronously, waits
for the indexed run to finish, verifies paragraph creation, and checks retrieval
for `Manfred Conrad helmet`.

## API-key/rate-limit behavior

- OpenRouter retries only transient failures, with a bounded default of two
  retries after the initial request.
- Completion sizes are bounded per role.
- OpenRouter embeddings are batched (16 paragraphs/request by default), so the
  178-paragraph Otranto import is not 178 separate embedding requests.
- Provider errors fail the run and are visible through `GenerationRun` instead
  of being replaced by fake content.
- The current NVIDIA free Nemotron endpoints are rate-limited; use a paid
  provider/model or local Ollama for sustained production workloads.
- Do not send confidential source material to a free endpoint unless its current
  provider data-use terms are acceptable for your project.

## Offline tests

Tests explicitly set:

```bash
LLM_DEFAULT_PROVIDER=mock
RESEARCH_PROVIDER=mock
```

This keeps deterministic unit/integration tests fast without making mock behavior
part of the real-project path.
