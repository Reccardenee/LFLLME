"""
Retrieval quality evaluation: precision/recall fixtures, ranking regression, temporal cases.
Refs: LFLLME.txt:1060 benchmark, graph_traversal_search, rerank, classifier
"""

from app.core.retrieval.service import RetrievalService
from app.core.retrieval.classifier import classify
from app.models.entity import Entity
from app.models.relationship import Relationship
from app.models.event import Event
from app.models.link import DocumentLink
from app.models.document import Document
from app.models.project import Project


def _make_project(db_session, name="QualProj"):
    p = Project(name=name)
    db_session.add(p)
    db_session.commit()
    db_session.refresh(p)
    return p


def test_retrieval_precision_recall_fixture(db_session):
    """Labeled fixture: 10 chunks, 2 relevant → precision@3, recall@5."""
    proj = _make_project(db_session, "PrecRec")
    svc = RetrievalService(db_session)
    # 2 relevant
    r1 = svc.add_chunk(project_id=proj.id, content="Marco is 34 years old, canonical age", entities=["Marco"], topics=["age"], type="episodic")
    r2 = svc.add_chunk(project_id=proj.id, content="Marco age 34 confirmed in chapter 3", entities=["Marco"], topics=["age"], type="episodic")
    # 8 distractors
    for i in range(8):
        svc.add_chunk(project_id=proj.id, content=f"Distractor {i}: Elena death in Veyra market", entities=["Elena"], topics=["death"], type="raw")

    retrieved = svc.search(project_id=proj.id, query="Marco age 34", top_k=5)
    retrieved_ids = {c.id for c, _ in retrieved}
    relevant_ids = {r1.id, r2.id}
    precision_at_5 = len(retrieved_ids & relevant_ids) / 5
    recall_at_5 = len(retrieved_ids & relevant_ids) / len(relevant_ids)

    # Should retrieve both relevant in top5 (recall 1.0), at least 1 in top3 precision >=0.33
    assert recall_at_5 == 1.0
    top3_ids = {c.id for c, _ in retrieved[:3]}
    assert len(top3_ids & relevant_ids) >= 1
    assert precision_at_5 >= 0.4

    # With entity filter, precision should not drop incorrectly
    filtered = svc.search(project_id=proj.id, query="Marco age 34", top_k=5, filters={"entity": "Marco"})
    filtered_ids = {c.id for c, _ in filtered}
    assert relevant_ids.issubset(filtered_ids)


def test_ranking_regression_hierarchical_and_rerank(db_session):
    """Ensure hierarchical weights and reranker demotion stable."""
    proj = _make_project(db_session, "RankReg")
    svc = RetrievalService(db_session)
    # Same content, different types: working should outrank raw after rerank/hierarchical
    c_raw = svc.add_chunk(project_id=proj.id, content="Marco distrusts Maria", type="raw", embedding=[1.0, 0.0])
    c_epi = svc.add_chunk(project_id=proj.id, content="Marco distrusts Maria", type="episodic", embedding=[1.0, 0.0])
    c_work = svc.add_chunk(project_id=proj.id, content="Marco distrusts Maria", type="working", embedding=[1.0, 0.0])

    hier = svc.hierarchical_search(project_id=proj.id, query="Marco distrusts Maria", query_embedding=[1.0, 0.0], top_k=3)
    assert hier[0][0].type == "working"
    assert hier[1][0].type == "episodic"

    # Contradiction: canonical age 34, contradictory chunk should be demoted after rerank
    from app.models.fact import Fact
    ent = Entity(project_id=proj.id, type="character", name="Marco")
    db_session.add(ent)
    db_session.commit()
    db_session.refresh(ent)
    fact = Fact(project_id=proj.id, entity_id=ent.id, type="fact", key="age", value=34, status="canonical")
    db_session.add(fact)
    db_session.commit()

    svc.add_chunk(project_id=proj.id, content="Marco was 34 years old", entities=["Marco"], type="episodic")
    svc.add_chunk(project_id=proj.id, content="Marco was 20 years old in town square", entities=["Marco"], type="episodic")
    ev = svc.search_with_evidence(project_id=proj.id, query="Marco age", top_k=2)
    reranked = svc.rerank(ev, "Marco age")
    # Consistent should beat contradictory
    assert reranked[0].contradiction == "CONSISTENT"
    assert reranked[0].rerank_score > reranked[1].rerank_score


def test_temporal_filtering_at_penalty(db_session):
    """Temporal at=chapter_10 should boost chapter_3 and penalize chapter_27."""
    proj = _make_project(db_session, "Temporal")
    svc = RetrievalService(db_session)
    c3 = svc.add_chunk(project_id=proj.id, content="Marco trust 0.8 chapter 3", entities=["Marco"], chapter_id="chapter_3", type="episodic")
    c27 = svc.add_chunk(project_id=proj.id, content="Marco distrusts Maria chapter 27", entities=["Marco", "Maria"], chapter_id="chapter_27", type="episodic")
    c54 = svc.add_chunk(project_id=proj.id, content="Silver opener chapter 54", entities=["opener"], chapter_id="chapter_54", type="episodic")

    # Without at, all considered
    evidence_no_at = svc.graph_traversal_search(project_id=proj.id, query="Marco trust", top_k=5)
    # With at=chapter_10, c27 (27>10) should be penalized, c3 boosted
    evidence_at10 = svc.graph_traversal_search(project_id=proj.id, query="Marco trust", top_k=5, at="chapter_10")
    # Find scores
    score_no_at_27 = next((e.score for e in evidence_no_at if e.chunk.id == c27.id), 0)
    score_at10_27 = next((e.score for e in evidence_at10 if e.chunk.id == c27.id), 0)
    assert score_at10_27 < score_no_at_27  # penalty applied
    # Check reason
    ev27_at10 = next(e for e in evidence_at10 if e.chunk.id == c27.id)
    assert "temporal_future_penalty" in ev27_at10.reasons
    # c3 should have temporal_proximity
    ev3_at10 = next(e for e in evidence_at10 if e.chunk.id == c3.id)
    assert "temporal_proximity" in ev3_at10.reasons

    # Parse robustness: ch1 vs chapter_1
    svc.add_chunk(project_id=proj.id, content="Elena died ch1", entities=["Elena"], chapter_id="ch1")
    # Should not throw
    evidence_ch1 = svc.graph_traversal_search(project_id=proj.id, query="Elena death", top_k=5, at="chapter_5")
    assert len(evidence_ch1) > 0


def test_classifier_coverage():
    assert classify("Who killed Elena?")["type"] == "continuity"
    assert classify("When did Marco discover the letter?")["type"] == "temporal"
    assert classify("Why does Maria lie?")["type"] == "causal"
    assert classify("Research papers about magic system")["type"] == "research"
    assert classify("What does Marco look like?")["type"] == "entity"
    # episodic without temporal keyword; "chapter" would trigger temporal before episodic
    assert classify("What happened to Elena? Summarize her arc")["type"] == "episodic"
    assert classify("When did chapter 3 happen?")["type"] == "temporal"
    # Low confidence fallback
    low = classify("blabla unknown xyz")
    assert low["confidence"] == 0.55
    assert low["type"] == "narrative"


def test_graph_hop_full_traversal(db_session):
    """entity→relationship→event→document→memory hop should produce via_event etc."""
    proj = _make_project(db_session, "GraphHop")
    svc = RetrievalService(db_session)

    # Entities
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    maria = Entity(project_id=proj.id, type="character", name="Maria")
    db_session.add_all([marco, maria])
    db_session.commit()
    db_session.refresh(marco)
    db_session.refresh(maria)

    # Relationship
    rel = Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=maria.id, relation="distrusts")
    db_session.add(rel)
    db_session.commit()

    # Documents
    d1 = Document(project_id=proj.id, type="scene", position=0, title="D1", content="a")
    d2 = Document(project_id=proj.id, type="scene", position=1, title="D2", content="b")
    db_session.add_all([d1, d2])
    db_session.commit()
    db_session.refresh(d1)
    db_session.refresh(d2)

    # Event linking marco/maria to d1
    ev = Event(project_id=proj.id, type="relationship.trust_changed", participants=[marco.id, maria.id], source_document_id=d1.id, effects={"trust_Maria": 0.2})
    db_session.add(ev)
    db_session.commit()

    # Link d1 → d2
    link = DocumentLink(source_project_id=proj.id, source_document_id=d1.id, target_project_id=proj.id, target_document_id=d2.id, relation="references")
    db_session.add(link)
    db_session.commit()

    # Chunks
    c1 = svc.add_chunk(project_id=proj.id, content="Marco distrusts Maria event", entities=["Marco", "Maria"], document_id=d1.id, type="episodic")
    c2 = svc.add_chunk(project_id=proj.id, content="Linked document continuation found via hop", entities=["Maria"], document_id=d2.id, type="episodic")

    # Query mentioning Marco should hop to c2 via event+link+relationship
    evidence = svc.graph_traversal_search(project_id=proj.id, query="Marco and Maria distrust", top_k=5)
    ids = {e.chunk.id for e in evidence}
    assert c1.id in ids
    assert c2.id in ids
    ev2 = next(e for e in evidence if e.chunk.id == c2.id)
    assert any(r in ev2.reasons for r in ["via_event", "via_graph_hop", "via_document_link", "via_relationship_hop", "via_seed_entity"])
    # Reasons should include hop markers
    assert "query_type:narrative" in ev2.reasons or "query_type:continuity" in ev2.reasons


def test_retrieval_isolation_recall_is_zero_cross_project(db_session):
    """Cross-project recall must be 0."""
    p_a = _make_project(db_session, "IsolA")
    p_b = _make_project(db_session, "IsolB")
    svc = RetrievalService(db_session)
    svc.add_chunk(project_id=p_a.id, content="Secret A: Marco age 34", entities=["Marco"])
    svc.add_chunk(project_id=p_b.id, content="Secret B: Marco age 99 impossible", entities=["Marco"])

    res_a = svc.search(project_id=p_a.id, query="Marco age")
    assert len(res_a) == 1 and "Secret A" in res_a[0][0].content
    res_b = svc.search(project_id=p_b.id, query="Marco age")
    assert len(res_b) == 1 and "Secret B" in res_b[0][0].content
