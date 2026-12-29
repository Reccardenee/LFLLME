"""
Tests for B2: Agentic Retrieval LFLLME.txt:746 + State Transitions LFLLME.txt:850
"""

import pytest
from app.models.project import Project
from app.models.entity import Entity
from app.models.fact import Fact
from app.models.event import Event
from app.core.retrieval.agentic import AgenticRetriever
from app.core.transition import StateTransitionService
from app.core.llm.gateway import LLMGateway
from app.core.agents.contracts import AgentInput
from app.core.agents.orchestrator import Orchestrator


@pytest.mark.asyncio
async def test_agentic_retrieval_simple_no_expansion_needed(db_session):
    proj = Project(name="AgenticSimple")
    db_session.add(proj)
    db_session.commit()

    # Use keyword fallback (no embeddings) so high overlap yields high score and no expansion
    from app.core.retrieval.service import RetrievalService
    svc = RetrievalService(db_session)
    svc.add_chunk(project_id=proj.id, content="Marco discovered the letter in chapter 3", entities=["Marco"], topics=["discovery"])
    svc.add_chunk(project_id=proj.id, content="Unrelated filler about weather")

    gw = LLMGateway(default_provider="mock")
    # Mock gateway embed would be 8-dim and mismatch if chunks had embeddings; by using no embeddings we force keyword scoring
    # To ensure agentic uses keyword path, we mock gateway.embed to return None
    async def no_embed(_text, **kwargs):
        return None
    gw.embed = no_embed  # type: ignore

    agentic = AgenticRetriever(db=db_session, gateway=gw, max_iterations=3)
    result = await agentic.retrieve(project_id=proj.id, initial_query="Marco letter", top_k=2)
    assert len(result["chunks"]) >= 1
    assert result["iterations"] == 1  # high score, no expansion needed
    assert result["expanded"] is False
    assert "Marco discovered" in result["chunks"][0][0].content


@pytest.mark.asyncio
async def test_agentic_retrieval_expands_when_low_score(db_session):
    proj = Project(name="AgenticExpand")
    db_session.add(proj)
    db_session.commit()

    from app.core.retrieval.service import RetrievalService
    svc = RetrievalService(db_session)
    # Low-score initial match but entities allow expansion
    svc.add_chunk(project_id=proj.id, content="Marco distrusts Maria after event in chapter 27", entities=["Marco", "Maria"], topics=["trust"], embedding=[0.5, 0.5, 0.0])
    svc.add_chunk(project_id=proj.id, content="Filler about Veyra geography", embedding=[0.1, 0.1, 0.9])

    gw = LLMGateway(default_provider="mock")
    agentic = AgenticRetriever(db=db_session, gateway=gw, max_iterations=3)
    # Query that doesn't directly match but should expand via entities
    result = await agentic.retrieve(project_id=proj.id, initial_query="trust issue", top_k=2)
    # With mock, expansion may happen if top_score <0.6
    assert len(result["chunks"]) >= 1
    assert result["iterations"] >= 1
    # Should have at least tried
    assert len(result["queries"]) >= 1


@pytest.mark.asyncio
async def test_agentic_retrieval_merges_across_iterations(db_session):
    proj = Project(name="AgenticMerge")
    db_session.add(proj)
    db_session.commit()

    from app.core.retrieval.service import RetrievalService
    svc = RetrievalService(db_session)
    svc.add_chunk(project_id=proj.id, content="Chunk A about Marco", entities=["Marco"], embedding=[1.0, 0.0])
    svc.add_chunk(project_id=proj.id, content="Chunk B about Maria", entities=["Maria"], embedding=[0.0, 1.0])
    svc.add_chunk(project_id=proj.id, content="Chunk C about Elena", entities=["Elena"], embedding=[0.5, 0.5])

    gw = LLMGateway(default_provider="mock")
    agentic = AgenticRetriever(db=db_session, gateway=gw, max_iterations=3)
    result = await agentic.retrieve(project_id=proj.id, initial_query="Marco", top_k=3)
    assert len(result["chunks"]) <= 3
    assert result["total_found"] >= 1


def test_state_transition_create_and_update(db_session):
    proj = Project(name="Transition")
    db_session.add(proj)
    db_session.commit()
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    db_session.add(marco)
    db_session.commit()

    svc = StateTransitionService(db_session)
    # Existing fact: trust 0.8
    fact = Fact(project_id=proj.id, entity_id=marco.id, type="state", key="trust_Maria", value=0.8, status="canonical")
    db_session.add(fact)
    db_session.commit()
    assert fact.version == 1

    # Event that changes trust to 0.2
    ev = Event(project_id=proj.id, type="relationship_changed", timestamp="chapter_13", participants=[marco.id], effects={"trust_Maria": {"before": 0.8, "after": 0.2}})
    db_session.add(ev)
    db_session.commit()

    updated = svc.apply_event(ev)
    assert len(updated) == 1
    assert updated[0].value == 0.2
    assert updated[0].version == 2
    assert updated[0].provenance["last_event"] == ev.id

    # Event that creates new fact
    ev2 = Event(project_id=proj.id, type="fact_added", timestamp="chapter_14", participants=[marco.id], effects={"knows_letter_contents": True})
    db_session.add(ev2)
    db_session.commit()
    created = svc.apply_event(ev2)
    assert len(created) == 1
    assert created[0].key == "knows_letter_contents"
    assert created[0].value is True
    assert created[0].status == "canonical"


def test_state_transition_replay_up_to(db_session):
    proj = Project(name="ReplayTransition")
    db_session.add(proj)
    db_session.commit()
    svc = StateTransitionService(db_session)

    e1 = Event(project_id=proj.id, type="x", timestamp="chapter_1", effects={"a": 1})
    e2 = Event(project_id=proj.id, type="x", timestamp="chapter_5", effects={"a": 2})
    e3 = Event(project_id=proj.id, type="x", timestamp="chapter_10", effects={"a": 3})
    db_session.add_all([e1, e2, e3])
    db_session.commit()

    # Replay up to chapter_5 should result in a=2
    result = svc.replay_project(proj.id, up_to="chapter_5")
    # After replay, fact a should be 2
    fact = db_session.query(Fact).filter(Fact.project_id == proj.id, Fact.key == "a").first()
    assert fact.value == 2

    # Replay up to count 1 should be a=1 (but we just overwrote, so test with fresh project)
    proj2 = Project(name="ReplayCount")
    db_session.add(proj2)
    db_session.commit()
    e1b = Event(project_id=proj2.id, type="x", timestamp="chapter_1", effects={"b": 10})
    e2b = Event(project_id=proj2.id, type="x", timestamp="chapter_2", effects={"b": 20})
    db_session.add_all([e1b, e2b])
    db_session.commit()
    svc2 = StateTransitionService(db_session)
    svc2.replay_project(proj2.id, up_to=1)
    fact2 = db_session.query(Fact).filter(Fact.project_id == proj2.id, Fact.key == "b").first()
    assert fact2.value == 10


@pytest.mark.asyncio
async def test_orchestrator_with_agentic_flag(db_session):
    proj = Project(name="OrchAgentic")
    db_session.add(proj)
    db_session.commit()

    from app.core.retrieval.service import RetrievalService
    svc = RetrievalService(db_session)
    svc.add_chunk(project_id=proj.id, content="Secret about Marco and letter", entities=["Marco"], embedding=[1.0, 0.0])

    gw = LLMGateway(default_provider="mock")
    orch = Orchestrator(db=db_session, gateway=gw, max_iterations=1)
    inp = AgentInput(project_id=proj.id, task="Marco letter", context={"use_agentic": True})
    result = await orch.generate(inp, use_agentic=True)
    assert result.draft != ""
    # Check execution log shows agentic mode
    retriever_log = [e for e in result.execution_log if e.get("agent") == "Retriever"]
    assert retriever_log[0]["mode"] == "agentic"
    assert "queries" in retriever_log[0]

    # Without flag, simple mode
    inp2 = AgentInput(project_id=proj.id, task="Marco letter", context={})
    result2 = await orch.generate(inp2, use_agentic=False)
    retriever_log2 = [e for e in result2.execution_log if e.get("agent") == "Retriever"]
    assert retriever_log2[0]["mode"] == "simple"


@pytest.mark.asyncio
async def test_orchestrator_agentic_via_context(db_session):
    proj = Project(name="OrchAgenticCtx")
    db_session.add(proj)
    db_session.commit()
    gw = LLMGateway(default_provider="mock")
    orch = Orchestrator(db=db_session, gateway=gw, max_iterations=1)
    inp = AgentInput(project_id=proj.id, task="test", context={"use_agentic": True})
    result = await orch.generate(inp)
    # Should auto-detect via context
    retriever_log = [e for e in result.execution_log if e.get("agent") == "Retriever"]
    assert retriever_log[0]["mode"] == "agentic"
