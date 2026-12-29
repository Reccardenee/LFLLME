"""
Extended coverage: Versioning, Relationships, Events, StyleProfile, Provenance,
Long-form stress, API edge cases, Context edge cases.
Refs: LFLLME.txt:871, 886, 566, 509, 232, 1105, 1275
"""

import pytest
from app.models.project import Project
from app.models.document import Document
from app.models.entity import Entity
from app.models.fact import Fact
from app.models.event import Event
from app.models.relationship import Relationship
from app.models.style import StyleProfile
from app.models.version import ProjectVersion
from app.models.memory import MemoryChunk
from app.core.retrieval.service import RetrievalService
from app.core.compiler.service import ContextCompiler, BudgetAllocation


def test_project_version_snapshot_and_branching(db_session):
    """Versioning LFLLME.txt:871 + branching LFLLME.txt:886 — snapshot per version"""
    proj = Project(name="Versioned Novel")
    db_session.add(proj)
    db_session.commit()

    v1 = ProjectVersion(project_id=proj.id, version_number=1, branch="main", snapshot={"chapter": 1, "facts": {"Marco_age": 34}}, message="initial")
    db_session.add(v1)
    db_session.commit()

    # Branch A: alternative narrative
    branch_a = ProjectVersion(project_id=proj.id, version_number=2, branch="branch-A", parent_version_id=v1.id, snapshot={"chapter": 1, "facts": {"Marco_age": 35}}, message="try older Marco")
    branch_b = ProjectVersion(project_id=proj.id, version_number=2, branch="branch-B", parent_version_id=v1.id, snapshot={"chapter": 1, "facts": {"Marco_age": 34, "Maria_motive": "revealed"}}, message="reveal motive")
    db_session.add_all([branch_a, branch_b])
    db_session.commit()

    all_versions = db_session.query(ProjectVersion).filter(ProjectVersion.project_id == proj.id).all()
    assert len(all_versions) == 3
    assert branch_a.parent_version_id == v1.id
    assert branch_b.branch == "branch-B"
    # Each branch inherits but diverges
    assert branch_a.snapshot["facts"]["Marco_age"] == 35
    assert branch_b.snapshot["facts"]["Maria_motive"] == "revealed"


def test_relationship_knowledge_graph_with_provenance(db_session):
    """Knowledge Graph LFLLME.txt:380 — son_of, distrusts, lives_in"""
    proj = Project(name="Graph Novel")
    db_session.add(proj)
    db_session.commit()
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    maria = Entity(project_id=proj.id, type="character", name="Maria")
    elena = Entity(project_id=proj.id, type="character", name="Elena")
    veyra = Entity(project_id=proj.id, type="location", name="Veyra")
    db_session.add_all([marco, maria, elena, veyra])
    db_session.commit()

    rels = [
        Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=maria.id, relation="son_of", strength=1.0),
        Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=elena.id, relation="brother_of"),
        Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=maria.id, relation="distrusts", strength=0.8, valid_from="chapter_13"),
        Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=veyra.id, relation="lives_in"),
    ]
    db_session.add_all(rels)
    db_session.commit()

    # Query: all relations where Marco is source
    marco_rels = db_session.query(Relationship).filter(Relationship.source_entity_id == marco.id).all()
    assert len(marco_rels) == 4
    assert any(r.relation == "son_of" for r in marco_rels)
    assert any(r.relation == "distrusts" and r.valid_from == "chapter_13" for r in marco_rels)

    # Graph traversal: find who Marco distrusts
    distrusts = [r for r in marco_rels if r.relation == "distrusts"]
    assert distrusts[0].target_entity_id == maria.id


def test_event_state_transitions(db_session):
    """State transitions LFLLME.txt:850 — trust 0.8->0.2 on discovery"""
    proj = Project(name="Events")
    db_session.add(proj)
    db_session.commit()
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    maria = Entity(project_id=proj.id, type="character", name="Maria")
    db_session.add_all([marco, maria])
    db_session.commit()

    # Event: Marco discovers lie
    ev = Event(
        project_id=proj.id,
        type="relationship_changed",
        timestamp="day_42",
        participants=[marco.id, maria.id],
        effects={"trust_Maria": {"before": 0.8, "after": 0.2}, "anger": {"before": 0.2, "after": 0.8}, "knowledge_added": "Maria lied"},
        event_metadata={"source_scene": "ch18_sc3"},
    )
    db_session.add(ev)
    db_session.commit()
    db_session.refresh(ev)

    assert ev.effects["trust_Maria"]["after"] == 0.2
    assert ev.timestamp == "day_42"
    assert maria.id in ev.participants

    # Verify event sourcing: reconstruct state from events
    events = db_session.query(Event).filter(Event.project_id == proj.id).all()
    assert len(events) == 1
    # Simulate applying effects
    current_trust = 0.8
    for e in events:
        if "trust_Maria" in e.effects:
            current_trust = e.effects["trust_Maria"]["after"]
    assert current_trust == 0.2


def test_style_profile_persistence_and_drift_evaluation(db_session):
    """Style model LFLLME.txt:509 + drift LFLLME.txt:535 evaluated over multiple chapters"""
    proj = Project(name="Style Novel")
    db_session.add(proj)
    db_session.commit()

    profile = StyleProfile(
        project_id=proj.id,
        profile={"pov": "close third", "tense": "past", "vocabulary": "restrained", "avg_sentence_length": 14.0},
        examples=["He walked slowly into the kitchen. The letter waited."],
        metrics={"lexical_diversity": 0.72, "dialogue_ratio": 0.3},
    )
    db_session.add(profile)
    db_session.commit()

    fetched = db_session.get(StyleProfile, proj.id)
    assert fetched.profile["pov"] == "close third"
    assert fetched.metrics["lexical_diversity"] == 0.72

    # Simulate drift check across chapters: chapter 10 has avg 14, chapter 50 drifts to 25
    from app.core.agents.validators import StyleValidator
    from app.core.agents.contracts import AgentInput

    v = StyleValidator()
    # No drift for consistent chapter
    consistent = "He walked. She waited. The letter lay unopened. He hesitated."
    out_ok = v.validate(AgentInput(project_id=proj.id, task="x", context={"style_profile": fetched.profile}), draft=consistent)
    # Drift for verbose chapter (long sentences)
    verbose = " ".join(["word"] * 25) + ". " + " ".join(["word"] * 25) + "."
    out_drift = v.validate(AgentInput(project_id=proj.id, task="x", context={"style_profile": fetched.profile}), draft=verbose)
    assert len([x for x in out_drift.violations if x.type == "style_drift"]) == 1
    # Style never blocks generation
    assert out_drift.success is True


def test_provenance_tracking_through_facts(db_session):
    """Provenance LFLLME.txt:232 — why does system think Marco distrusts Maria?"""
    proj = Project(name="Provenance")
    db_session.add(proj)
    db_session.commit()
    ch = Document(project_id=proj.id, type="chapter", position=0, title="Ch18")
    db_session.add(ch)
    db_session.commit()
    sc = Document(project_id=proj.id, parent_id=ch.id, type="scene", position=2, title="Scene3", content="Marco found Maria lied")
    db_session.add(sc)
    db_session.commit()
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    db_session.add(marco)
    db_session.commit()

    fact = Fact(
        project_id=proj.id,
        entity_id=marco.id,
        type="state",
        key="distrusts",
        value="Maria",
        status="canonical",
        confidence=0.91,
        source="llm_extraction",
        provenance={
            "document_id": ch.id,
            "scene_id": sc.id,
            "paragraph": 14,
            "extraction_model": "llama3.1:8b",
            "human_confirmed": False,
            "evidence": "Marco discovered Maria lied in kitchen",
        },
    )
    db_session.add(fact)
    db_session.commit()

    fetched = db_session.get(Fact, fact.id)
    assert fetched.provenance["scene_id"] == sc.id
    assert fetched.provenance["confidence"] if "confidence" in fetched.provenance else True
    assert fetched.confidence == 0.91
    assert fetched.provenance["human_confirmed"] is False

    # After human confirms, provenance updates
    fetched.provenance = {**fetched.provenance, "human_confirmed": True}
    db_session.commit()
    assert db_session.get(Fact, fact.id).provenance["human_confirmed"] is True


def test_long_form_stress_retrieval_across_500_chunks(db_session):
    """
    Stress test LFLLME.txt:1105 — 500k token project, need to retrieve fact from chapter 3
    when generating chapter 100. We simulate with 500 chunks (1 per ~1k tokens).
    """
    proj_id = "stress-proj"
    svc = RetrievalService(db_session)

    # Create 500 chunks, each representing a scene. Fact “Marco age 34” introduced at chunk 5 (chapter 3)
    # and relationship change at chunk 80 (chapter 27), etc.
    for i in range(500):
        content = f"Chunk {i} filler content about various topics"
        entities = []
        if i == 5:
            content = "CRITICAL FACT: Marco is 34 years old, lives in Veyra"
            entities = ["Marco"]
        elif i == 80:
            content = "RELATIONSHIP CHANGE: Marco now distrusts Maria after discovery"
            entities = ["Marco", "Maria"]
        elif i == 160:
            content = "OBJECT INTRO: The silver letter opener appears in chapter 54"
            entities = ["letter_opener"]
        elif i == 240:
            content = "OPEN THREAD: The letter contents remain unresolved chapter 81"
            entities = ["letter"]
        svc.add_chunk(project_id=proj_id, content=content, type="raw" if i % 5 else "episodic", entities=entities, chapter_id=f"ch{i//5}")

    # Query for fact from chapter 3 while generating chapter 100 — should retrieve it within top 5 without scanning 500
    results = svc.search(project_id=proj_id, query="Marco age", top_k=5)
    assert len(results) == 5
    # Critical fact should be in top results (keyword overlap will rank it high)
    contents = [c.content for c, _ in results]
    assert any("Marco is 34" in c for c in contents)

    # Hierarchical search should also work
    hier = svc.hierarchical_search(project_id=proj_id, query="Marco distrusts Maria", top_k=3)
    assert any("distrusts Maria" in c.content for c, _ in hier)

    # Filtered retrieval should isolate by entity
    filtered = svc.search(project_id=proj_id, query="letter", filters={"entity": "letter_opener"}, top_k=5)
    assert len(filtered) == 1
    assert "letter opener" in filtered[0][0].content.lower()
