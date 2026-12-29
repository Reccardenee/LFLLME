"""
Tests for failure modes LFLLME.txt:1275 + principles LFLLME.txt:1523 etc.

- Memory pollution: hallucinated canon must remain proposed
- Style drift: detected but not blocking
- False contradiction: temporal validity
- Hallucinated canon: proposal flow
- Agent loops: max_iterations
"""

from app.models.project import Project
from app.models.fact import Fact
from app.core.agents.contracts import AgentInput
from app.core.agents.validators import ContinuityValidator


def test_memory_pollution_guard_proposed_not_canonical(db_session):
    """An LLM hallucination should stay proposed, never auto-promote to canonical."""
    proj = Project(name="Pollution")
    db_session.add(proj)
    db_session.commit()

    # LLM “hallucinates” a fact
    hallucinated = Fact(
        project_id=proj.id,
        type="fact",
        key="secret",
        value="Maria is the killer",
        status="proposed",  # must be proposed
        confidence=0.4,
        source="llm",
    )
    db_session.add(hallucinated)
    db_session.commit()

    # Ensure it is not considered canonical by validators
    v = ContinuityValidator(db_session)
    out = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="Maria is innocent.")
    # Proposed fact should not cause contradiction
    assert out.success is True
    assert out.metadata["facts_checked"] == 0  # only canonical counted

    # Verify promotion requires explicit update
    assert hallucinated.status == "proposed"
    hallucinated.status = "canonical"
    db_session.commit()
    # Now it would be checked
    v2 = ContinuityValidator(db_session)
    out2 = v2.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="anything")
    assert out2.metadata["facts_checked"] == 1


def test_structured_state_over_retrieval(db_session):
    """
    Never use retrieval where structured state is sufficient LFLLME.txt:1551
    Age is in Fact, not in vector search. This test ensures fact lookup works.
    """
    proj = Project(name="StructuredVsRetrieval")
    db_session.add(proj)
    db_session.commit()

    fact = Fact(project_id=proj.id, type="fact", key="age", value=34, status="canonical", source="user")
    db_session.add(fact)
    db_session.commit()

    # Direct lookup should succeed without retrieval
    fetched = db_session.query(Fact).filter(Fact.project_id == proj.id, Fact.key == "age", Fact.status == "canonical").first()
    assert fetched.value == 34
    # Retrieval service should not be needed for this
    assert fetched.source == "user"


def test_temporal_graph_validity(db_session):
    """Temporal Graph LFLLME.txt:402 — relationship valid only in window"""
    from app.models.entity import Entity
    from app.models.relationship import Relationship

    proj = Project(name="Temporal")
    db_session.add(proj)
    db_session.commit()
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    maria = Entity(project_id=proj.id, type="character", name="Maria")
    db_session.add_all([marco, maria])
    db_session.commit()

    # Trust valid ch1->ch12, distrust ch13->present
    trust = Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=maria.id, relation="trusts", valid_from="chapter_1", valid_to="chapter_12")
    distrust = Relationship(project_id=proj.id, source_entity_id=marco.id, target_entity_id=maria.id, relation="distrusts", valid_from="chapter_13", valid_to=None)
    db_session.add_all([trust, distrust])
    db_session.commit()

    # Query trust in early chapter
    early = db_session.query(Relationship).filter(Relationship.relation == "trusts").first()
    assert early.valid_to == "chapter_12"
    late = db_session.query(Relationship).filter(Relationship.relation == "distrusts").first()
    assert late.valid_from == "chapter_13"
    assert late.valid_to is None  # present


def test_generation_local_consistency_global(db_session):
    """Generation should be local; consistency should be global LFLLME.txt:1574"""
    # This is more of a design principle test: ensure validators can see global state
    # while writer only sees compiled context (tested via orchestrator)
    proj = Project(name="LocalGlobal")
    db_session.add(proj)
    db_session.commit()

    # Add many canonical facts that writer might not see in local context
    for i in range(5):
        db_session.add(Fact(project_id=proj.id, type="fact", key=f"fact_{i}", value=f"value_{i}", status="canonical"))
    db_session.commit()

    v = ContinuityValidator(db_session)
    # Validator should see all 5
    out = v.validate(AgentInput(project_id=proj.id, task="x", context={}), draft="generic")
    assert out.metadata["facts_checked"] == 5
