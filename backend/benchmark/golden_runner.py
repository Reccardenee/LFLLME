"""
Golden corpus runner — evaluation asset, not synthetic benchmark.
Loads backend/tests/fixtures/golden/queries.jsonl and measures retrieval/validation against known relevant sets.
"""

import json
import pathlib
from dataclasses import dataclass

MANIFEST = pathlib.Path(__file__).parent.parent / "tests" / "fixtures" / "golden" / "manifest.json"
QUERIES = pathlib.Path(__file__).parent.parent / "tests" / "fixtures" / "golden" / "queries.jsonl"


@dataclass
class GoldenResult:
    query_id: str
    recall_at_5: float
    precision_at_5: float
    mrr: float
    passed: bool


def load_queries():
    qs = []
    with open(QUERIES, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                qs.append(json.loads(line))
    return qs


def build_golden_project(db):
    """Create synthetic project with chunks whose content contains marker strings matching expected_chunks."""
    from app.models.project import Project
    from app.models.entity import Entity
    from app.models.fact import Fact
    from app.models.document import Document
    from app.core.retrieval.service import RetrievalService

    proj = Project(name="GoldenProject")
    db.add(proj)
    db.commit()
    db.refresh(proj)

    # Entities for graph
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    maria = Entity(project_id=proj.id, type="character", name="Maria")
    elena = Entity(project_id=proj.id, type="character", name="Elena")
    veyra = Entity(project_id=proj.id, type="location", name="Veyra")
    db.add_all([marco, maria, elena, veyra])
    db.commit()

    # Canonical facts for contradiction traps
    facts = [
        Fact(project_id=proj.id, entity_id=marco.id, type="fact", key="age", value=34, status="canonical", is_locked=True),
        Fact(project_id=proj.id, type="constraint", key="reveal_after", value="The identity of the killer cannot be revealed before chapter 30", status="canonical"),
        Fact(project_id=proj.id, entity_id=marco.id, type="state", key="trust_Maria", value=0.2, status="canonical"),
        Fact(project_id=proj.id, entity_id=elena.id, type="fact", key="vital_status", value="dead", status="canonical", is_locked=True),
    ]
    db.add_all(facts)

    # Relationships for graph traversal
    from app.models.relationship import Relationship
    rels = [
        Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=veyra.id, relation="lives_in"),
        Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=maria.id, relation="distrusts", valid_from="chapter_13"),
        Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=maria.id, relation="trusts", valid_to="chapter_12"),
    ]
    db.add_all(rels)
    db.commit()

    # Documents
    d1 = Document(project_id=proj.id, type="chapter", position=0, title="Chapter 1")
    d8 = Document(project_id=proj.id, type="chapter", position=7, title="Chapter 8")
    d13 = Document(project_id=proj.id, type="chapter", position=12, title="Chapter 13")
    db.add_all([d1, d8, d13])
    db.commit()

    svc = RetrievalService(db)
    # Markers exactly as in queries expected_chunks
    svc.add_chunk(project_id=proj.id, content="marco_age_34: Marco is 34 years old", entities=["Marco"], topics=["age"], type="episodic", chapter_id="chapter_3")
    svc.add_chunk(project_id=proj.id, content="marco_age_20: Marco was 20 distractor", entities=["Marco"], type="raw", chapter_id="chapter_1")
    svc.add_chunk(project_id=proj.id, content="maria_profile: Maria is 28, informant", entities=["Maria"], type="entity")
    svc.add_chunk(project_id=proj.id, content="veyra_location: Marco lives in Veyra ancient city", entities=["Marco","Veyra"], topics=["location","home","live"], type="semantic")
    svc.add_chunk(project_id=proj.id, content="letter_discovery: Marco discovered the letter in kitchen", entities=["Marco"], topics=["letter"], type="episodic", chapter_id="chapter_1", document_id=d1.id)
    svc.add_chunk(project_id=proj.id, content="magic_rule: Magic requires sacrifice", entities=[], topics=["magic"], type="semantic")
    svc.add_chunk(project_id=proj.id, content="distrust_event: Marco distrusts Maria after event", entities=["Marco","Maria"], type="episodic", chapter_id="chapter_13", document_id=d8.id)
    svc.add_chunk(project_id=proj.id, content="relationship_distrusts: Marco distrusts Maria relationship", entities=["Marco","Maria"], type="semantic")
    svc.add_chunk(project_id=proj.id, content="relationship_son_of: Marco son_of Maria", entities=["Marco","Maria"], type="semantic")
    svc.add_chunk(project_id=proj.id, content="elena_death_day42: Elena died day 42", entities=["Elena"], type="episodic", chapter_id="chapter_8")
    svc.add_chunk(project_id=proj.id, content="accident_17: Accident_17 caused by Unknown", entities=["Elena"], type="semantic")
    svc.add_chunk(project_id=proj.id, content="opener_ch54: Silver opener introduced chapter 54", entities=["opener"], type="episodic", chapter_id="chapter_54")
    svc.add_chunk(project_id=proj.id, content="link_kitchen_market: kitchen scene linked to market", entities=[], type="raw", document_id=d1.id)
    svc.add_chunk(project_id=proj.id, content="trust_08_ch1: trust Maria 0.8 chapter 1", entities=["Marco","Maria"], type="episodic", chapter_id="chapter_1")
    svc.add_chunk(project_id=proj.id, content="distrust_02_ch13: Marco's current distrust level is 0.2 in chapter 13 regarding trust with Maria", entities=["Marco","Maria"], topics=["trust","distrust","level"], type="episodic", chapter_id="chapter_13")
    svc.add_chunk(project_id=proj.id, content="letter_ch1: letter from chapter 1", entities=["Marco"], type="episodic", chapter_id="chapter_1")
    svc.add_chunk(project_id=proj.id, content="killer_unknown_ch10: Marco in chapter 10 killer unknown before chapter 30 knowledge", entities=["Marco"], topics=["killer","knowledge"], type="episodic", chapter_id="chapter_5")
    svc.add_chunk(project_id=proj.id, content="elena_dead: Elena is dead", entities=["Elena"], type="semantic")
    svc.add_chunk(project_id=proj.id, content="elena_alive: Elena is alive distractor", entities=["Elena"], type="raw")
    svc.add_chunk(project_id=proj.id, content="trust_Maria constraint: reveal_after chapter 30", entities=[], type="semantic")
    svc.add_chunk(project_id=proj.id, content="lacks_knowledge_killer: Marco lacks knowledge of killer", entities=["Marco"], type="semantic")
    svc.add_chunk(project_id=proj.id, content="killer_unknown_to_maria: Maria does not know killer", entities=["Maria"], type="semantic")
    svc.add_chunk(project_id=proj.id, content="constraint_reveal_after_30: The identity of the killer cannot be revealed before chapter 30", entities=[], type="constraint")
    svc.add_chunk(project_id=proj.id, content="research_roman: Roman calendar reforms", entities=[], topics=["roman"], type="semantic")
    svc.add_chunk(project_id=proj.id, content="research_magic: magic requires sacrifice research", entities=[], topics=["magic"], type="semantic")

    return proj


def evaluate_golden(db, top_k=5):
    """Run all queries, compute recall@k, precision, mrr."""
    queries = load_queries()
    proj = build_golden_project(db)
    from app.core.retrieval.service import RetrievalService
    svc = RetrievalService(db)
    results = []
    for q in queries:
        qid = q["id"]
        query = q["query"]
        expected = set(q.get("expected_chunks", []))
        at = q.get("at")
        # Choose retrieval method: graph for most, simple for basic
        if q["query_type"] in ("temporal", "causal", "continuity"):
            evidence = svc.graph_traversal_search(project_id=proj.id, query=query, top_k=top_k, at=at)
            retrieved_contents = [e.chunk.content for e in evidence]
        else:
            evidence = svc.search(project_id=proj.id, query=query, top_k=top_k)
            retrieved_contents = [c.content for c, _ in evidence]
        # Match expected markers as substring in retrieved content
        retrieved_markers = set()
        for content in retrieved_contents:
            for marker in expected:
                if marker in content:
                    retrieved_markers.add(marker)
        # Also handle not_expected
        not_expected = set(q.get("not_expected", []))
        retrieved_not = {m for m in not_expected if any(m in c for c in retrieved_contents)}
        # Metrics
        recall = len(retrieved_markers & expected) / len(expected) if expected else 1.0
        precision = len(retrieved_markers & expected) / top_k if top_k else 0
        # MRR: rank of first relevant
        mrr = 0.0
        for rank, content in enumerate(retrieved_contents, start=1):
            if any(m in content for m in expected):
                mrr = 1.0 / rank
                break
        # Contradiction: should not retrieve not_expected higher than expected
        passed = recall >= 0.5 and not retrieved_not
        if not_expected and retrieved_not:
            passed = False
        results.append(GoldenResult(query_id=qid, recall_at_5=recall, precision_at_5=precision, mrr=mrr, passed=passed))
    # Overall
    avg_recall = sum(r.recall_at_5 for r in results) / len(results) if results else 0
    avg_precision = sum(r.precision_at_5 for r in results) / len(results) if results else 0
    avg_mrr = sum(r.mrr for r in results) / len(results) if results else 0
    passed = sum(1 for r in results if r.passed)
    return {
        "results": results,
        "avg_recall_at_5": avg_recall,
        "avg_precision_at_5": avg_precision,
        "avg_mrr": avg_mrr,
        "passed": passed,
        "total": len(results),
        "pass_rate": passed / len(results) if results else 0,
    }


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.pool import StaticPool
    from sqlalchemy.orm import sessionmaker
    from app.db.session import Base
    import app.models
    engine = create_engine("sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    out = evaluate_golden(db)
    print(f"Recall@5 {out['avg_recall_at_5']:.2f} Precision@5 {out['avg_precision_at_5']:.2f} MRR {out['avg_mrr']:.2f} Passed {out['passed']}/{out['total']}")
    for r in out["results"]:
        status = "PASS" if r.passed else "FAIL"
        print(f"{status} {r.query_id} R:{r.recall_at_5:.1f} P:{r.precision_at_5:.2f} MRR:{r.mrr:.2f}")
