"""
Tests for Memory & Retrieval: vector/fallback + filtered + hierarchical
Refs: LFLLME.txt:349, 368, 310, 271
"""

from app.core.retrieval.service import RetrievalService, cosine_similarity, keyword_score


def test_cosine_similarity_edge_cases():
    assert cosine_similarity([], []) == 0.0
    assert cosine_similarity([1, 0], [0, 1]) == 0.0
    assert abs(cosine_similarity([1, 0], [1, 0]) - 1.0) < 1e-9
    assert abs(cosine_similarity([1, 1], [1, 1]) - 1.0) < 1e-9
    # Orthogonal vectors after normalization
    assert cosine_similarity([1, 0, 0], [0, 1, 0]) == 0.0


def test_keyword_score():
    assert keyword_score("Marco Maria", "Marco distrusts Maria") == 1.0  # both tokens present
    assert keyword_score("Marco Maria", "Marco walks alone") == 0.5
    assert keyword_score("", "anything") == 0.0
    assert keyword_score("unknown topic", "completely different content") == 0.0


def test_add_and_search_keyword_fallback(db_session):
    """Fallback when embeddings unavailable — keyword overlap."""
    proj_id = "proj-1"
    svc = RetrievalService(db_session)

    svc.add_chunk(project_id=proj_id, content="Marco discovered the letter in the kitchen", entities=["Marco"], topics=["discovery"])
    svc.add_chunk(project_id=proj_id, content="Maria lives in Veyra and distrusts Marco", entities=["Maria", "Marco"], topics=["relationship"])
    svc.add_chunk(project_id=proj_id, content="Elena died on day 42 in an accident", entities=["Elena"], topics=["death"])
    svc.add_chunk(project_id=proj_id, content="Teleportation requires line-of-sight. Magic requires sacrifice.", entities=[], topics=["magic"])

    # Query about Marco's discovery — should rank first chunk highest
    results = svc.search(project_id=proj_id, query="Marco discovered letter")
    assert len(results) == 4  # all chunks returned, sorted
    top_chunk, top_score = results[0]
    assert "Marco discovered the letter" in top_chunk.content
    assert top_score > 0.5

    # Query about Elena
    results2 = svc.search(project_id=proj_id, query="Elena death day 42")
    assert "Elena died" in results2[0][0].content


def test_filtered_retrieval(db_session):
    """Filtered retrieval LFLLME.txt:368 — filter before semantic ranking."""
    proj_id = "proj-filter"
    svc = RetrievalService(db_session)

    svc.add_chunk(project_id=proj_id, content="Dialogue scene: Marco argues with Maria", type="raw", entities=["Marco", "Maria"], chunk_metadata={"scene_type": "dialogue"})
    svc.add_chunk(project_id=proj_id, content="Narrative scene: Marco walks alone in Veyra", type="raw", entities=["Marco"])
    svc.add_chunk(project_id=proj_id, content="Dialogue scene: Elena speaks to Maria", type="raw", entities=["Elena", "Maria"])

    # Filter by entity Marco — should exclude Elena-only chunk
    results = svc.search(project_id=proj_id, query="dialogue", filters={"entity": "Marco"})
    assert all("Marco" in (c.entities or []) for c, _ in results)
    assert len(results) == 2

    # Filter by type
    svc.add_chunk(project_id=proj_id, content="Episodic: Marco discovered letter", type="episodic", entities=["Marco"])
    results_type = svc.search(project_id=proj_id, query="Marco", filters={"type": "episodic"})
    assert len(results_type) == 1
    assert results_type[0][0].type == "episodic"


def test_vector_similarity_ranking(db_session):
    """When embeddings provided, cosine similarity is used."""
    proj_id = "proj-vec"
    svc = RetrievalService(db_session)

    # Create deterministic embeddings: similar vectors should rank higher
    # Embedding [1,0,0] vs [0.9,0.1,0] vs [0,1,0]
    svc.add_chunk(project_id=proj_id, content="A: about Marco", embedding=[1.0, 0.0, 0.0])
    svc.add_chunk(project_id=proj_id, content="B: about Marco slightly different", embedding=[0.9, 0.1, 0.0])
    svc.add_chunk(project_id=proj_id, content="C: about Elena", embedding=[0.0, 1.0, 0.0])

    results = svc.search(project_id=proj_id, query="Marco", query_embedding=[1.0, 0.0, 0.0])
    # Rank should be A > B > C by cosine
    contents = [c.content for c, _ in results]
    assert contents[0].startswith("A:")
    assert contents[1].startswith("B:")
    assert contents[2].startswith("C:")


def test_hierarchical_search_weights(db_session):
    """Hierarchical memory LFLLME.txt:310 — working/episodic boosted."""
    proj_id = "proj-hier"
    svc = RetrievalService(db_session)

    # Same content, different types — hierarchical should boost working/episodic
    svc.add_chunk(project_id=proj_id, content="Marco distrusts Maria", type="raw", embedding=[1.0, 0.0])
    svc.add_chunk(project_id=proj_id, content="Marco distrusts Maria", type="episodic", embedding=[1.0, 0.0])
    svc.add_chunk(project_id=proj_id, content="Marco distrusts Maria", type="working", embedding=[1.0, 0.0])

    # With same embedding & query, hierarchical weighting should put working first
    results = svc.hierarchical_search(project_id=proj_id, query="Marco distrusts Maria", query_embedding=[1.0, 0.0])
    types_in_order = [c.type for c, _ in results]
    # working (1.3) > episodic (1.2) > raw (1.0)
    assert types_in_order[0] == "working"
    assert types_in_order[1] == "episodic"


def test_retrieval_isolation_between_projects(db_session):
    svc = RetrievalService(db_session)
    svc.add_chunk(project_id="proj-A", content="Secret A content")
    svc.add_chunk(project_id="proj-B", content="Secret B content")

    results_a = svc.search(project_id="proj-A", query="Secret")
    results_b = svc.search(project_id="proj-B", query="Secret")

    assert len(results_a) == 1 and "A" in results_a[0][0].content
    assert len(results_b) == 1 and "B" in results_b[0][0].content


def test_top_k_respected(db_session):
    svc = RetrievalService(db_session)
    for i in range(10):
        svc.add_chunk(project_id="proj-k", content=f"Chunk {i} about Marco")

    results = svc.search(project_id="proj-k", query="Marco", top_k=3)
    assert len(results) == 3


def test_contradiction_classification_and_reranker(db_session):
    from app.models.fact import Fact
    from app.models.entity import Entity

    proj_id = "proj-contra"
    svc = RetrievalService(db_session)

    # Add canonical fact: Marco age is 34
    marco = Entity(project_id=proj_id, type="character", name="Marco")
    db_session.add(marco)
    db_session.commit()
    db_session.refresh(marco)

    fact_age = Fact(
        project_id=proj_id,
        entity_id=marco.id,
        type="fact",
        key="age",
        value=34,
        status="canonical",
        confidence=1.0,
    )
    db_session.add(fact_age)
    db_session.commit()

    # Add 2 chunks: one consistent (age 34), one contradictory (age 20)
    svc.add_chunk(project_id=proj_id, content="Marco was 34 years old when he left Veyra.", entities=["Marco"])
    svc.add_chunk(project_id=proj_id, content="Marco was 20 years old when he met Maria in the town square.", entities=["Marco"])

    evidence = svc.search_with_evidence(project_id=proj_id, query="Marco age")
    assert len(evidence) == 2

    # Check that contradiction is flagged
    contra_ev = next(e for e in evidence if "20" in e.chunk.content)
    consistent_ev = next(e for e in evidence if "34" in e.chunk.content)
    assert contra_ev.contradiction == "CONTRADICTORY"
    assert consistent_ev.contradiction == "CONSISTENT"

    # Reranking should demote contradictory evidence
    reranked = svc.rerank(evidence, "Marco age")
    assert reranked[0].chunk.id == consistent_ev.chunk.id
    assert reranked[0].rerank_score > reranked[1].rerank_score

