# Golden Corpus v1 — LFLLME Evaluation Asset

Curated 25-query initial set. **Evaluation asset**, not unit fixture — drives `benchmark/golden_runner.py` regression.

## Layout

```
golden/
  manifest.json        # counts, thresholds, format
  queries.jsonl        # 25 lines: {id, source, license, query_type, scenario, query, expected_chunks, at?}
  expected/
    retrieval.json     # relevant sets for recall/precision
    validation.json    # expected violations per claim
    generation.json    # must_use / must_not per task
  README.md            # this file
```

## Source Types

- `curated` (this set): versioned in-repo, deterministic CI.
- `contributor` (future): `source:contributor, consent_version, anonymized, license` per `manifest.json` provenance.

## Adding External Corpus

Place under `contributor/` with `manifest.json` `source:contributor`. Ensure anonymized, licensed.

## Harness

`benchmark/golden_runner.py` builds synthetic project with known chunks matching `expected_chunks` markers, runs `graph_traversal_search`, computes `recall@5/precision@5/mrr/provenance`.

Run: `python -m benchmark.golden_runner --size small`
CI: `pytest tests/unit/test_golden_recall.py` gates `recall@5 >=0.8`.
