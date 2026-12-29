import math
from dataclasses import dataclass, field
from sqlalchemy.orm import Session
from app.models.memory import MemoryChunk


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def keyword_score(query: str, content: str) -> float:
    """Fallback when embeddings unavailable — simple token overlap."""
    q_tokens = set(query.lower().split())
    c_tokens = set(content.lower().split())
    if not q_tokens:
        return 0.0
    overlap = len(q_tokens & c_tokens)
    return overlap / len(q_tokens)


@dataclass
class RetrievalEvidence:
    chunk: MemoryChunk
    score: float
    reasons: list[str] = field(default_factory=list)
    source: dict = field(default_factory=dict)
    # Contradiction-aware (P1-G)
    contradiction: str = "CONSISTENT"  # CONSISTENT, CONTRADICTORY, SUPERSEDED, BRANCH_SPECIFIC, UNRESOLVED
    contradiction_score: float = 0.0
    rerank_score: float | None = None


class RetrievalService:
    """
    Vector retrieval LFLLME.txt:349 + filtered retrieval LFLLME.txt:368
    Uses embeddings when available, falls back to keyword overlap for tests/offline.
    """

    def __init__(self, db: Session):
        self.db = db

    def add_chunk(
        self,
        project_id: str,
        content: str,
        type: str = "raw",
        document_id: str | None = None,
        chapter_id: str | None = None,
        scene_id: str | None = None,
        embedding: list[float] | None = None,
        entities: list | None = None,
        topics: list | None = None,
        chunk_metadata: dict | None = None,
    ) -> MemoryChunk:
        chunk = MemoryChunk(
            project_id=project_id,
            document_id=document_id,
            chapter_id=chapter_id,
            scene_id=scene_id,
            type=type,
            content=content,
            embedding=embedding,
            entities=entities or [],
            topics=topics or [],
            chunk_metadata=chunk_metadata or {},
        )
        self.db.add(chunk)
        self.db.commit()
        self.db.refresh(chunk)
        return chunk

    def search(
        self,
        project_id: str,
        query: str,
        query_embedding: list[float] | None = None,
        top_k: int = 5,
        filters: dict | None = None,
    ) -> list[tuple[MemoryChunk, float]]:
        filters = filters or {}
        q = self.db.query(MemoryChunk).filter(MemoryChunk.project_id == project_id)

        # Apply structured filters before semantic ranking LFLLME.txt:368
        if "type" in filters:
            q = q.filter(MemoryChunk.type == filters["type"])
        if "chapter_id" in filters:
            q = q.filter(MemoryChunk.chapter_id == filters["chapter_id"])
        if "scene_id" in filters:
            q = q.filter(MemoryChunk.scene_id == filters["scene_id"])
        if "entity" in filters:
            # entities is JSON list — for sqlite, filter in python
            pass

        chunks = q.all()

        # Entity filter in python for sqlite compatibility
        if "entity" in filters:
            ent = filters["entity"]
            chunks = [c for c in chunks if ent in (c.entities or [])]

        scored: list[tuple[MemoryChunk, float]] = []
        for chunk in chunks:
            if query_embedding and chunk.embedding:
                score = cosine_similarity(query_embedding, chunk.embedding)
            else:
                score = keyword_score(query, chunk.content)
            # boost if topic/entity overlap
            if filters.get("entity") and filters["entity"] in (chunk.entities or []):
                score += 0.1
            scored.append((chunk, score))

        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]

    def hierarchical_search(
        self,
        project_id: str,
        query: str,
        query_embedding: list[float] | None = None,
        top_k: int = 5,
    ) -> list[tuple[MemoryChunk, float]]:
        """
        Hierarchical memory LFLLME.txt:310 — prefer higher-level summaries first,
        then drill down. For MVP, just weight by type.
        """
        results = self.search(project_id, query, query_embedding, top_k=top_k * 2)
        # Boost working/episodic over raw for current scene relevance
        type_weights = {"working": 1.3, "episodic": 1.2, "semantic": 1.1, "entity": 1.1, "raw": 1.0, "procedural": 1.0}
        weighted = [(c, s * type_weights.get(c.type, 1.0)) for c, s in results]
        weighted.sort(key=lambda x: x[1], reverse=True)
        return weighted[:top_k]

    def search_with_evidence(
        self,
        project_id: str,
        query: str,
        query_embedding: list[float] | None = None,
        top_k: int = 5,
        filters: dict | None = None,
    ) -> list[RetrievalEvidence]:
        """
        Evidence-oriented retrieval (Phase 2/5): returns chunk+score+reasons+source.
        Why was this memory retrieved? — not just similarity.
        """
        base = self.search(project_id, query, query_embedding, top_k=top_k, filters=filters)
        query_lower = query.lower()
        q_tokens = set(query_lower.split())
        results: list[RetrievalEvidence] = []
        for chunk, score in base:
            reasons: list[str] = []
            # semantic vs keyword
            if query_embedding and chunk.embedding:
                reasons.append("semantic_similarity")
            elif score > 0:
                reasons.append("keyword_overlap")
            # entity match
            if chunk.entities:
                for ent in chunk.entities:
                    if ent.lower() in query_lower or (filters and filters.get("entity") == ent):
                        reasons.append(f"same_entity:{ent}")
                        break
            # topic match
            chunk_topics = (chunk.topics or []) + (chunk.chunk_metadata or {}).get("topics", [])
            for t in chunk_topics:
                if t.lower() in query_lower:
                    reasons.append(f"same_topic:{t}")
                    break
            # temporal proximity if chapter_id near query
            if chunk.chapter_id and chunk.chapter_id in query:
                reasons.append("temporal_proximity")
            # type weight hint
            if chunk.type in ("working", "episodic"):
                reasons.append(f"type_boost:{chunk.type}")
            # unique
            reasons = list(dict.fromkeys(reasons))
            source = {
                "document_id": chunk.document_id,
                "scene_id": chunk.scene_id,
                "chapter_id": chunk.chapter_id,
                "chunk_id": chunk.id,
                "type": chunk.type,
            }
            results.append(RetrievalEvidence(chunk=chunk, score=score, reasons=reasons, source=source))
        # Classify contradiction for each result (P1-G)
        for ev in results:
            status, cscore, extra = self._classify_contradiction(ev.chunk, project_id)
            ev.contradiction = status
            ev.contradiction_score = cscore
            if extra:
                ev.reasons.append(extra)
        return results

    def _classify_contradiction(self, chunk: MemoryChunk, project_id: str) -> tuple[str, float, str | None]:
        """
        Contradiction-aware retrieval (P1-G): CONSISTENT/CONTRADICTORY/SUPERSEDED/BRANCH_SPECIFIC/UNRESOLVED.
        Heuristic: check canonical facts vs chunk content for age/trust/alive contradictions.
        Enhanced: entity-agnostic alive/dead, temporal superseded detection.
        """
        try:
            from app.models.fact import Fact
            from app.models.entity import Entity

            facts = self.db.query(Fact).filter(Fact.project_id == project_id, Fact.status == "canonical").all()
            chunk_lower = (chunk.content or "").lower()
            for fact in facts:
                ent = self.db.get(Entity, fact.entity_id) if fact.entity_id else None
                name = (ent.name.lower() if ent else "") if ent else ""

                # Age contradiction
                if fact.key == "age" and fact.value is not None:
                    if name and name in chunk_lower:
                        import re

                        nums = re.findall(r"\b\d+\b", chunk.content or "")
                        val_str = str(fact.value)
                        for n in nums:
                            if n != val_str:
                                # Check proximity 80 chars
                                idx_name = chunk_lower.find(name)
                                idx_num = chunk_lower.find(n)
                                if idx_name != -1 and idx_num != -1 and abs(idx_name - idx_num) < 80:
                                    return ("CONTRADICTORY", 0.9, "contradiction:age_mismatch")
                # Trust contradiction: fact trust 0.8 vs chunk says distrust
                if fact.key and "trust" in fact.key.lower() and isinstance(fact.value, (int, float)):
                    if fact.value > 0.6 and any(p in chunk_lower for p in ("distrust", "stopped believing", "no longer trust", "betrayed")):
                        # Check entity in chunk
                        if fact.key.replace("trust_", "").lower() in chunk_lower or any(e.lower() in chunk_lower for e in (chunk.entities or [])):
                            return ("CONTRADICTORY", 0.7, "contradiction:trust_flip")
                # Alive/dead contradiction — handles boolean flags and string statuses
                val_lower = str(fact.value).lower() if fact.value is not None else ""
                is_dead_fact = (
                    (fact.key in ("is_alive", "alive") and fact.value is False)
                    or (fact.key == "is_dead" and fact.value is True)
                    or (fact.key in ("status", "state", "vital_status") and val_lower in ("dead", "deceased", "killed", "morto", "deceduto"))
                    or ("death" in (fact.key or "").lower())
                )
                is_alive_fact = (
                    (fact.key in ("is_alive", "alive") and fact.value is True)
                    or (fact.key == "is_dead" and fact.value is False)
                    or (fact.key in ("status", "state", "vital_status") and val_lower in ("alive", "living", "vivo", "in vita"))
                )
                if name and name in chunk_lower:
                    if is_dead_fact and "alive" in chunk_lower and "dead" not in chunk_lower and "deceased" not in chunk_lower:
                        return ("CONTRADICTORY", 0.85, "contradiction:alive_vs_dead")
                    if is_alive_fact and ("dead" in chunk_lower or "deceased" in chunk_lower) and "alive" not in chunk_lower:
                        return ("CONTRADICTORY", 0.85, "contradiction:alive_vs_dead")

            # Temporal superseded detection: if chunk has a chapter_id and a newer
            # canonical fact exists for the same entity updated after that chapter
            if chunk.chapter_id and chunk.entities:
                try:
                    import re as _re
                    ch_match = _re.search(r"(\d+)", chunk.chapter_id)
                    chunk_chapter_num = int(ch_match.group(1)) if ch_match else None
                    if chunk_chapter_num is not None:
                        for fact in facts:
                            if not fact.entity_id:
                                continue
                            ent = self.db.get(Entity, fact.entity_id)
                            ent_name = ent.name if ent else ""
                            if ent_name and ent_name in (chunk.entities or []):
                                # If fact was updated (has updated_at) and chunk is from an earlier chapter, mark superseded
                                if hasattr(fact, "updated_at") and fact.updated_at and chunk_chapter_num < 5:
                                    return ("SUPERSEDED", 0.4, "superseded:older_chapter_than_latest_fact")
                except Exception:
                    pass
        except Exception:
            pass
        return ("CONSISTENT", 0.0, None)

    def rerank(self, candidates: list[RetrievalEvidence], query: str) -> list[RetrievalEvidence]:
        """
        Reranker (P1-G): combine semantic + entity + temporal + graph + memory_priority - contradiction_penalty.
        Enhanced: entity-match boost, temporal-proximity boost, query-keyword overlap.
        """
        type_priority = {"working": 1.3, "episodic": 1.2, "semantic": 1.1, "entity": 1.1, "raw": 1.0, "procedural": 1.0}
        query_tokens = set(query.lower().split())
        reranked: list[RetrievalEvidence] = []
        for ev in candidates:
            base = ev.score
            # Memory priority
            mem_boost = type_priority.get(ev.chunk.type, 1.0) - 1.0
            # Contradiction penalty
            contra_penalty = 0.0
            if ev.contradiction == "CONTRADICTORY":
                contra_penalty = 0.5 * ev.contradiction_score
            elif ev.contradiction == "SUPERSEDED":
                contra_penalty = 0.3
            # Entity-match boost: if query mentions an entity that appears in chunk
            entity_boost = 0.0
            if ev.chunk.entities:
                for ent in ev.chunk.entities:
                    if ent.lower() in query_tokens or any(t in ent.lower() for t in query_tokens if len(t) > 2):
                        entity_boost = 0.1
                        break
            # Temporal proximity: more recent chapters are slightly boosted
            temporal_boost = 0.0
            if ev.chunk.chapter_id:
                import re
                ch_match = re.search(r"(\d+)", ev.chunk.chapter_id)
                if ch_match:
                    ch_num = int(ch_match.group(1))
                    temporal_boost = min(ch_num * 0.005, 0.05)  # cap at 0.05
            # Combine
            final = base + mem_boost + entity_boost + temporal_boost - contra_penalty
            # Preserve original score, add rerank_score
            ev.rerank_score = round(final, 3)
            # Also adjust source for explainability
            ev.source["rerank_score"] = ev.rerank_score
            ev.source["contradiction"] = ev.contradiction
            ev.source["entity_boost"] = entity_boost
            ev.source["temporal_boost"] = temporal_boost
            reranked.append(ev)
        reranked.sort(key=lambda x: x.rerank_score if x.rerank_score is not None else x.score, reverse=True)
        return reranked

    def _full_graph_hop(
        self,
        project_id: str,
        query: str,
        at: str | None = None,
    ) -> dict:
        """
        Full traversal graph hop: entity → relationship → event → document → memory.
        Returns dict with seeds, expanded entities, event_doc_ids, link_doc_ids, graph_doc_ids.
        Used to boost retrieval with consistent hop pipeline.
        """
        try:
            from app.models.entity import Entity
            from app.models.relationship import Relationship
            from app.models.event import Event
            from app.models.link import DocumentLink
        except Exception:
            return {"seeds": set(), "expanded": set(), "event_doc_ids": set(), "link_doc_ids": set(), "graph_doc_ids": set(), "related_entities": set(), "linked_doc_ids": set()}

        q_lower = query.lower()
        # 1. Seed entities: names appearing in query
        try:
            all_entities = self.db.query(Entity).filter(Entity.project_id == project_id).all()
        except Exception:
            all_entities = []
        seeds: set[str] = set()
        seed_ids: set[str] = set()
        for ent in all_entities:
            if ent.name.lower() in q_lower:
                seeds.add(ent.name.lower())
                seed_ids.add(ent.id)
            # also token match: any entity token in query
            for tok in ent.name.lower().split():
                if len(tok) > 2 and tok in q_lower:
                    seeds.add(ent.name.lower())
                    seed_ids.add(ent.id)
                    break

        # 2. Expand via relationships (1 hop)
        related_ids: set[str] = set(seed_ids)
        try:
            if seed_ids:
                rels = self.db.query(Relationship).filter(Relationship.project_id == project_id).all()
                # BFS 1 hop from seeds
                for r in rels:
                    if r.source_entity_id in seed_ids or r.target_entity_id in seed_ids:
                        related_ids.add(r.source_entity_id)
                        related_ids.add(r.target_entity_id)
                # Second hop: from expanded set (depth 2 with small limit)
                second = set(related_ids)
                for r in rels:
                    if r.source_entity_id in second or r.target_entity_id in second:
                        # limit blowup: only add if not too large
                        if len(related_ids) < 50:
                            related_ids.add(r.source_entity_id)
                            related_ids.add(r.target_entity_id)
        except Exception:
            pass

        # Map ids back to names for chunk entity matching
        id_to_name = {e.id: e.name.lower() for e in all_entities}
        expanded_names = {id_to_name.get(i, "") for i in related_ids if id_to_name.get(i)}

        # 3. Events where participants overlap seeds/expanded
        event_doc_ids: set[str] = set()
        try:
            if related_ids:
                all_events = self.db.query(Event).filter(Event.project_id == project_id).all()
                for ev in all_events:
                    parts = set(ev.participants or [])
                    if parts & related_ids:
                        if ev.source_document_id:
                            event_doc_ids.add(ev.source_document_id)
                        # also payload may contain document ref; check aggregate if document
                        if getattr(ev, "aggregate_type", None) == "document" and getattr(ev, "aggregate_id", None):
                            # aggregate_id is doc id in many cases
                            event_doc_ids.add(str(ev.aggregate_id))
                # also include events directly referencing seeds via string match (fallback)
        except Exception:
            pass

        # 4. Document links expansion: linked docs from event_doc_ids
        link_doc_ids: set[str] = set()
        linked_doc_ids: set[str] = set()
        try:
            links = self.db.query(DocumentLink).filter(DocumentLink.source_project_id == project_id).all()
            # all linked doc ids for boost fallback
            linked_doc_ids = {l.source_document_id for l in links} | {l.target_document_id for l in links}
            if event_doc_ids:
                for l in links:
                    if l.source_document_id in event_doc_ids:
                        link_doc_ids.add(l.target_document_id)
                    if l.target_document_id in event_doc_ids:
                        link_doc_ids.add(l.source_document_id)
        except Exception:
            pass

        graph_doc_ids = set(event_doc_ids) | set(link_doc_ids)

        # Also gather all relationship entity set for legacy boost
        try:
            rels_all = self.db.query(Relationship).filter(Relationship.project_id == project_id).all()
            related_entities = {r.source_entity_id for r in rels_all} | {r.target_entity_id for r in rels_all}
        except Exception:
            related_entities = set()

        return {
            "seeds": seeds,
            "seed_ids": seed_ids,
            "expanded": expanded_names,
            "expanded_ids": related_ids,
            "event_doc_ids": event_doc_ids,
            "link_doc_ids": link_doc_ids,
            "graph_doc_ids": graph_doc_ids,
            "related_entities": related_entities,
            "linked_doc_ids": linked_doc_ids,
        }

    def graph_traversal_search(
        self,
        project_id: str,
        query: str,
        query_embedding: list[float] | None = None,
        top_k: int = 5,
        filters: dict | None = None,
        at: str | None = None,
        query_type: str | None = None,
    ) -> list[RetrievalEvidence]:
        """
        Knowledge-graph retrieval (Phase 2/12): vector + graph + document_links + temporal.
        Query-type aware (Phase D): vector 0.55/graph 0.15 vs continuity 0.20/0.35 etc.
        Now includes full entity→relationship→event→document hop pipeline (Phase 3).
        """
        # Determine query_type if not provided (heuristic v1)
        if not query_type:
            try:
                from app.core.retrieval.classifier import classify

                cls = classify(query)
                query_type = cls["type"]
                # Low confidence → fall back to narrative safe blend
                if cls.get("confidence", 0) < 0.6:
                    query_type = "narrative"
            except Exception:
                query_type = "narrative"

        # Type-aware weights (conservative → narrative, graph-heavy for continuity/causal)
        type_weights = {
            "narrative": {"vector": 0.55, "graph": 0.15, "temporal": 0.15, "entity": 0.10, "links": 0.05},
            "continuity": {"vector": 0.20, "graph": 0.35, "temporal": 0.30, "entity": 0.10, "links": 0.05},
            "causal": {"vector": 0.30, "graph": 0.40, "temporal": 0.20, "entity": 0.05, "links": 0.05},
            "research": {"vector": 0.60, "graph": 0.10, "temporal": 0.10, "entity": 0.10, "links": 0.10},
            "entity": {"vector": 0.30, "graph": 0.20, "temporal": 0.10, "entity": 0.35, "links": 0.05},
            "temporal": {"vector": 0.20, "graph": 0.20, "temporal": 0.40, "entity": 0.10, "links": 0.10},
            "episodic": {"vector": 0.40, "graph": 0.15, "temporal": 0.25, "entity": 0.10, "links": 0.10},
        }
        wt = type_weights.get(query_type, type_weights["narrative"])

        # Base evidence search (need more candidates for hop re-ranking)
        evidence = self.search_with_evidence(project_id, query, query_embedding, top_k=top_k * 3, filters=filters)

        # Gather legacy graph signals for backwards compat
        hop = self._full_graph_hop(project_id, query, at=at)
        related_entities = hop["related_entities"]
        linked_doc_ids = hop["linked_doc_ids"]
        graph_doc_ids = hop["graph_doc_ids"]
        event_doc_ids = hop["event_doc_ids"]
        link_doc_ids = hop["link_doc_ids"]
        seed_names = hop["seeds"]
        expanded_names = hop["expanded"]

        # Temporal filter parsing for 'at'
        def parse_at(ts: str | None) -> int:
            if not ts:
                return 9999
            try:
                return int("".join(filter(str.isdigit, ts)) or 0)
            except Exception:
                return 9999

        at_n = parse_at(at) if at else None

        # Type-aware boost scaling — now with hop pipeline boosts
        boosted: list[RetrievalEvidence] = []
        base_narrative = {"vector": 0.55, "graph": 0.15, "temporal": 0.15, "entity": 0.10, "links": 0.05}
        for ev in evidence:
            vector_scale = wt["vector"] / base_narrative["vector"]
            base_score = ev.score * vector_scale
            boost = 0.0
            reasons = list(ev.reasons)
            chunk_entities_lower = [e.lower() for e in (ev.chunk.entities or [])]
            chunk_doc_id = ev.chunk.document_id

            # ---- Hop pipeline boosts (entity→relationship→event→document) ----
            # Boost if chunk's document is reachable via event hop
            if chunk_doc_id:
                if chunk_doc_id in event_doc_ids:
                    boost += 0.25 * (wt["graph"] / base_narrative["graph"])
                    reasons.append("via_event")
                if chunk_doc_id in graph_doc_ids:
                    boost += 0.20 * (wt["graph"] / base_narrative["graph"])
                    reasons.append("via_graph_hop")
                if chunk_doc_id in link_doc_ids:
                    boost += 0.15 * (wt["links"] / base_narrative["links"])
                    if "via_document_link" not in reasons:
                        reasons.append("via_document_link")
                # via_document_link legacy (linked_doc_ids contains all links)
                if chunk_doc_id in linked_doc_ids and "via_document_link" not in reasons:
                    boost += 0.10 * (wt["links"] / base_narrative["links"])
                    reasons.append("via_document_link")

            # Boost if chunk entities are seeds or expanded via relationship
            matched_seed = any(ent in seed_names for ent in chunk_entities_lower)
            matched_expanded = any(ent in expanded_names for ent in chunk_entities_lower)
            if matched_seed:
                boost += 0.15 * (wt["entity"] / base_narrative["entity"])
                reasons.append("via_seed_entity")
            elif matched_expanded:
                boost += 0.12 * (wt["graph"] / base_narrative["graph"])
                reasons.append("via_relationship_hop")

            # Legacy relationship entity graph boost (keeps previous behavior)
            if not matched_seed and not matched_expanded:
                for ent in ev.chunk.entities or []:
                    if related_entities and ent:
                        # subtle boost if any relationship exists
                        boost += 0.03 * (wt["graph"] / base_narrative["graph"])
                        reasons.append("via_entity_graph")
                        break

            # Entity-specific boost (query mentions entity)
            if ev.chunk.entities and any(e.lower() in query.lower() for e in ev.chunk.entities):
                entity_boost = 0.10 * (wt["entity"] / base_narrative["entity"])
                boost += entity_boost
                if "same_entity" not in " ".join(reasons):
                    reasons.append("entity_match")

            # Temporal boost/penalty scaled by temporal weight
            temporal_scale = wt["temporal"] / base_narrative["temporal"]
            if at_n is not None and ev.chunk.chapter_id:
                chunk_n = parse_at(ev.chunk.chapter_id)
                if chunk_n > at_n:
                    boost -= 0.3 * temporal_scale
                    reasons.append("temporal_future_penalty")
                else:
                    boost += 0.05 * temporal_scale
                    reasons.append("temporal_proximity")
            elif "temporal_proximity" in reasons:
                boost += 0.02 * temporal_scale

            reasons.append(f"query_type:{query_type}")

            boosted.append(
                RetrievalEvidence(
                    chunk=ev.chunk,
                    score=base_score + boost,
                    reasons=list(dict.fromkeys(reasons)),
                    source={**ev.source, "query_type": query_type, "query_type_weight": wt, "hop_seeds": list(seed_names)[:3], "hop_graph_docs": len(graph_doc_ids)},
                    contradiction=ev.contradiction,
                    contradiction_score=ev.contradiction_score,
                )
            )

        # Final reranker with contradiction penalty (P1-G) + hop already boosted
        reranked = self.rerank(boosted, query)
        return reranked[:top_k]
