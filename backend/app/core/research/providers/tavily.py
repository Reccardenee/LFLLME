import datetime
import logging

import httpx

from .base import SearchProvider

logger = logging.getLogger(__name__)


class TavilyProvider(SearchProvider):
    """Real web search via Tavily API."""

    def __init__(self, api_key: str, base_url: str = "https://api.tavily.com", timeout: float = 15.0):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    async def search(self, query: str, top_k: int = 3) -> list[dict]:
        url = f"{self.base_url}/search"
        payload = {
            "api_key": self.api_key,
            "query": query,
            "max_results": top_k,
            "search_depth": "advanced",
            "include_answer": True,
            "include_images": False,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.post(url, json=payload)
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.warning("Tavily search failed for '%s': %s", query, e)
            raise

        results = data.get("results") or []
        answer = data.get("answer") or ""
        now = datetime.datetime.now(datetime.timezone.utc).isoformat() + "Z"
        findings: list[dict] = []

        for idx, r in enumerate(results[:top_k]):
            title = r.get("title") or f"Tavily result {idx+1}"
            url_r = r.get("url") or ""
            content = r.get("content") or r.get("raw_content") or answer or ""
            # Truncate evidence
            evidence = (content[:500] + "…") if len(content) > 500 else content
            if not evidence:
                evidence = title
            published = r.get("published_date") or r.get("publishedDate") or ""
            # Score → confidence 0.5-0.9
            raw_score = r.get("score", 0.7)
            try:
                conf = max(0.5, min(0.9, float(raw_score)))
            except Exception:
                conf = 0.65

            findings.append(
                {
                    "claim": title,
                    "evidence": evidence,
                    "source": f"tavily:{url_r or title}",
                    "source_url": url_r,
                    "source_title": title,
                    "published_at": published or now,
                    "retrieved_at": now,
                    "evidence_span": evidence[:120],
                    "confidence": conf,
                }
            )

        # If we got fewer than requested but have an answer, synthesize one more
        if not findings and answer:
            findings.append(
                {
                    "claim": answer[:120],
                    "evidence": answer,
                    "source": "tavily:answer",
                    "source_url": "",
                    "source_title": "Tavily Answer",
                    "published_at": now,
                    "retrieved_at": now,
                    "evidence_span": answer[:120],
                    "confidence": 0.6,
                }
            )

        return findings[:top_k]
