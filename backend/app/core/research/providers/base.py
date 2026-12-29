from abc import ABC, abstractmethod


class SearchProvider(ABC):
    """Abstract search provider for research — real web search or mock."""

    @abstractmethod
    async def search(self, query: str, top_k: int = 3) -> list[dict]:
        """
        Returns list of findings each with:
          claim, evidence, source, source_url, source_title, published_at, retrieved_at, evidence_span, confidence
        """
        ...
