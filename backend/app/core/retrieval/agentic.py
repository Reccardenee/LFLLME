"""
Agentic Retrieval LFLLME.txt:746
Iterative: query -> retrieve -> reason -> new query -> retrieve (max 3 iterations)
"""

from typing import Any
from sqlalchemy.orm import Session
from app.core.retrieval.service import RetrievalService
from app.core.llm.gateway import LLMGateway


class AgenticRetriever:
    """
    Wraps RetrievalService with LLM-guided query expansion.
    For mock/offline, uses keyword expansion from retrieved entities/topics.
    """

    def __init__(self, db: Session, gateway: LLMGateway | None = None, max_iterations: int = 3):
        self.db = db
        self.svc = RetrievalService(db)
        self.gateway = gateway or LLMGateway(default_provider="mock")
        self.max_iterations = max_iterations

    async def retrieve(
        self,
        project_id: str,
        initial_query: str,
        top_k: int = 5,
        filters: dict | None = None,
    ) -> dict:
        """
        Returns {chunks: list[(MemoryChunk, score)], iterations: int, queries: list[str], expanded: bool}
        """
        filters = filters or {}
        queries = [initial_query]
        all_chunks: dict[str, Any] = {}  # id -> (chunk, score)
        expanded = False

        for iteration in range(self.max_iterations):
            query = queries[-1]
            # Use embedding if gateway can embed (mock does)
            try:
                q_emb = await self.gateway.embed(query)
            except:
                q_emb = None

            results = self.svc.search(project_id=project_id, query=query, query_embedding=q_emb, top_k=top_k, filters=filters)

            # Merge results by id, keep highest score
            for chunk, score in results:
                if chunk.id not in all_chunks or score > all_chunks[chunk.id][1]:
                    all_chunks[chunk.id] = (chunk, score)

            # Decide if need another iteration: if top score < 0.5 and we have entities/topics to expand
            top_score = max((s for _, s in results), default=0)
            if iteration < self.max_iterations - 1 and top_score < 0.6 and results:
                # Expand query using retrieved entities/topics
                entities = set()
                topics = set()
                for chunk, _ in results[:2]:
                    entities.update(chunk.entities or [])
                    topics.update(chunk.topics or [])
                    # Also add metadata topics
                    topics.update((chunk.chunk_metadata or {}).get("topics", []))

                # Generate new query
                if entities or topics:
                    # Try LLM to generate better query, fallback to keyword expansion
                    try:
                        new_query = await self._llm_expand_query(initial_query, list(entities), list(topics))
                    except:
                        new_query = f"{initial_query} {' '.join(list(entities)[:2])} {' '.join(list(topics)[:2])}"

                    if new_query and new_query not in queries:
                        queries.append(new_query)
                        expanded = True
                        continue
            break

        # Sort merged chunks by score descending and return top_k
        sorted_chunks = sorted(all_chunks.values(), key=lambda x: x[1], reverse=True)[:top_k]

        return {
            "chunks": sorted_chunks,
            "iterations": len(queries),
            "queries": queries,
            "expanded": expanded,
            "total_found": len(all_chunks),
        }

    async def _llm_expand_query(self, original: str, entities: list[str], topics: list[str]) -> str:
        # Phase 6: constrain expansion to observed entities/topics/canonical facts only — reformulate, don't invent
        allowed = set(w.lower() for w in original.split()) | {e.lower() for e in entities} | {t.lower() for t in topics}
        prompt = (
            f"Original query: {original}\n"
            f"Allowed entities (observed): {entities}\n"
            f"Allowed topics (observed): {topics}\n"
            "Generate an improved search query to find missing context. "
            "You may ONLY use words from the original query or the allowed entities/topics above. "
            "Do not invent new characters, locations, or events. Reformulate, do not hallucinate. "
            "Return only the query on one line."
        )
        resp = await self.gateway.generate_for_role(prompt, role="validator")
        content = resp.content.strip()
        if content.startswith("[MOCK"):
            # Fallback to keyword expansion for mock — strictly observed
            return f"{original} {' '.join(entities[:2])}"
        candidate = content.split("\n")[0].strip()[:200]
        # Safety filter: if candidate introduces many new capitalized tokens not in allowed, fall back
        import re

        new_tokens = set(re.findall(r"\b[A-Z][a-z]+\b", candidate))
        allowed_cap = {e for e in entities} | {t for t in topics if t and t[0].isupper()}
        # Count truly new proper nouns (not in allowed)
        new_proper = [t for t in new_tokens if t not in allowed_cap and t.lower() not in allowed]
        if len(new_proper) >= 2:
            # Too many inventions — fallback to constrained keyword expansion
            return f"{original} {' '.join(entities[:2])}"
        return candidate
