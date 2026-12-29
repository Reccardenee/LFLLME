# Contributor Corpus — External Writer Program (Phase 2)

This directory is for **external writer-contributed** evaluation data. It is **not** part of the 25-query curated `../manifest.json` CI gate.

## Why separate?

- **Curated `../` (internal):** deterministic, versioned, fast, no IP/consent ambiguity.
- **Contributor `contributor/`:** realism, diversity, but requires `consent_version`, `license`, `anonymized`.

## Schema

Each entry in `contributor/queries.jsonl` must include provenance:

```json
{
  "id": "contrib-temporal-001",
  "source": "contributor",
  "license": "CC-BY-4.0",
  "consent_version": "2026-09-01",
  "anonymized": true,
  "contributor": "author_pseudonym",
  "scenario": "temporal - trust flip chapter 13",
  "query": "Did Marco trust Maria when they met in the market?",
  "query_type": "temporal",
  "expected_chunks": ["trust_08_ch1"],
  "at": "chapter_5"
}
```

Required fields: `id, source, license, query, query_type, expected_chunks`.
For `contributor` source also: `consent_version, anonymized`.

## Adding

1. Copy `template.json` (if needed) to `queries.jsonl` line.
2. Run `python -m benchmark.golden_runner --include-contributor` (future flag) to validate.
3. PR must include `README` entry and pass `test_golden_contributor_schema` (checks `source`, `license`, `consent_version`).

## Not yet enabled in CI

`tests/unit/test_golden_recall.py` only loads `queries.jsonl` (curated). Contributor harness will be `test_golden_contributor.py` with `pytest.mark.skipif` if folder empty.

See `../README.md` for harness details.
