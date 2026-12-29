import datetime


class MockSearchProvider:
    """Deterministic mock — used for tests/offline."""

    async def search(self, query: str, top_k: int = 3) -> list[dict]:
        now = datetime.datetime.now(datetime.timezone.utc).isoformat() + "Z"
        base = [
            {
                "claim": f"{query} — finding 1: relevant",
                "evidence": f"Evidence for {query} from synthetic source 1",
                "source": "synthetic:source1",
                "source_url": "https://example.com/source1",
                "source_title": f"Source 1 for {query[:20]}",
                "published_at": "2024-01-15T00:00:00Z",
                "retrieved_at": now,
                "evidence_span": f"Evidence for {query} from synthetic source 1",
                "confidence": 0.75,
            },
            {
                "claim": f"{query} — finding 2: corroborating",
                "evidence": f"Supporting evidence for {query}",
                "source": "synthetic:source2",
                "source_url": "https://example.com/source2",
                "source_title": f"Source 2 for {query[:20]}",
                "published_at": "2024-02-01T00:00:00Z",
                "retrieved_at": now,
                "evidence_span": f"Supporting evidence for {query}",
                "confidence": 0.65,
            },
            {
                "claim": f"{query} — finding 3: alternative view",
                "evidence": f"Alternative perspective on {query}",
                "source": "synthetic:source3",
                "source_url": "https://example.com/source3",
                "source_title": f"Source 3 for {query[:20]}",
                "published_at": "2024-03-10T00:00:00Z",
                "retrieved_at": now,
                "evidence_span": f"Alternative perspective on {query}",
                "confidence": 0.55,
            },
        ]
        return base[:top_k]
