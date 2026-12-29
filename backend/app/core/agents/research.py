"""
Research agent V3 — citation graph + fact finding with real web search (Tavily) + fallback.
"""

import logging
from dataclasses import dataclass
from fastapi import HTTPException
from sqlalchemy.orm import Session
from app.models.fact import Fact
from app.models.memory import MemoryChunk
from app.core.llm.gateway import LLMGateway

logger = logging.getLogger(__name__)


@dataclass
class ResearchResult:
    query: str
    findings: list[dict]  # each {claim, evidence, source, confidence, source_url, ...}
    facts_created: list[str]  # fact ids


class ResearchAgent:
    def __init__(self, db: Session, gateway: LLMGateway | None = None, search_provider=None):
        self.db = db
        self.gateway = gateway or LLMGateway(default_provider="mock")
        if search_provider is not None:
            self.search_provider = search_provider
        else:
            self.search_provider = self._build_provider()

    def _build_provider(self):
        from app.config import settings

        pref = getattr(settings, "research_provider", "tavily")
        if pref == "mock":
            # Explicitly selected test/offline mode only.
            from app.core.research.providers.mock_provider import MockSearchProvider
            return MockSearchProvider()
        if pref != "tavily":
            raise RuntimeError(f"Unsupported RESEARCH_PROVIDER={pref!r}; use tavily or mock.")
        key = getattr(settings, "tavily_api_key", None)
        if not key:
            raise RuntimeError(
                "RESEARCH_PROVIDER=tavily but TAVILY_API_KEY is missing. "
                "Configure Tavily or explicitly choose RESEARCH_PROVIDER=mock for offline tests."
            )
        from app.core.research.providers.tavily import TavilyProvider
        return TavilyProvider(api_key=key, base_url=getattr(settings, "tavily_base_url", "https://api.tavily.com"))

    async def research(self, project_id: str, query: str, top_k: int = 3) -> ResearchResult:
        # Use search provider (real Tavily if configured, else deterministic mock)
        base_claims: list[dict] | None = None
        provider_name = type(self.search_provider).__name__
        try:
            base_claims = await self.search_provider.search(query, top_k=top_k)
            logger.info("Research provider %s returned %s findings for '%s'", provider_name, len(base_claims or []), query)
        except Exception as e:
            logger.error("Research provider %s failed for '%s': %s", provider_name, query, e)
            raise HTTPException(status_code=502, detail=f"Research provider failed: {e}") from e

        if not base_claims:
            raise HTTPException(
                status_code=502,
                detail=f"Research provider {provider_name} returned no results for the query.",
            )

        # Optional LLM refinement: keep deterministic but allow future enrichment via gateway
        # For now we trust provider findings; gateway could be used to rephrase claims if needed.
        # Keep existing behavior: if gateway is mock and provider already gave results, don't call LLM.
        # If provider was mock and we want to mimic previous gateway call, it's already synthetic.

        # Create facts as proposed (not canonical until validated) LFLLME.txt:1599
        # Phase 15: unified provenance (Claim→Evidence→Source) same as fiction canon
        facts_created: list[str] = []
        for item in base_claims:
            fact = Fact(
                project_id=project_id,
                type="fact",
                key=f"research_{query[:10].replace(' ', '_')}_{len(facts_created)}",
                value={"claim": item["claim"], "evidence": item["evidence"], "source": item["source"]},
                status="proposed",
                confidence=item.get("confidence", 0.6),
                source="research_agent",
                provenance={
                    "research_query": query,
                    "source": item["source"],
                    "source_url": item.get("source_url"),
                    "source_title": item.get("source_title"),
                    "published_at": item.get("published_at"),
                    "retrieved_at": item.get("retrieved_at"),
                    "evidence_span": item.get("evidence_span", (item["evidence"] or "")[:120]),
                    "confidence": item.get("confidence", 0.6),
                    "status": "proposed",
                    "provider": provider_name,
                },
            )
            self.db.add(fact)
            self.db.flush()
            facts_created.append(fact.id)
            # Also add memory chunk for retrieval with evidence provenance
            chunk = MemoryChunk(
                project_id=project_id,
                type="semantic",
                content=f"Research: {item['claim']} Evidence: {item['evidence']}",
                chunk_metadata={
                    "source": item["source"],
                    "source_url": item.get("source_url"),
                    "research_query": query,
                    "published_at": item.get("published_at"),
                    "retrieved_at": item.get("retrieved_at"),
                    "provider": provider_name,
                },
                entities=[],
                topics=[query[:20]],
            )
            self.db.add(chunk)

        self.db.commit()
        return ResearchResult(query=query, findings=base_claims, facts_created=facts_created)

    def _deterministic_claims(self, query: str, top_k: int) -> list[dict]:
        # Deterministic synthetic findings for tests — with full provenance (Phase 15)
        import datetime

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
