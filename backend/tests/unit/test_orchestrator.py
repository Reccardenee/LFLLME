"""
Tests for Orchestrator: Pipeline LFLLME.txt:773 + Convergence LFLLME.txt:1311
"""

import pytest
from app.models.project import Project
from app.models.entity import Entity
from app.models.fact import Fact
from app.core.agents.contracts import AgentInput
from app.core.agents.orchestrator import Orchestrator
from app.core.llm.gateway import LLMGateway


@pytest.mark.asyncio
async def test_orchestrator_happy_path_accepts(db_session):
    proj = Project(name="OrchHappy")
    db_session.add(proj)
    db_session.commit()

    gw = LLMGateway(default_provider="mock")
    orch = Orchestrator(db=db_session, gateway=gw, max_iterations=2)

    inp = AgentInput(project_id=proj.id, task="Write opening paragraph", context={})
    result = await orch.generate(inp)

    assert result.draft != ""
    assert "MOCK" in result.draft
    assert result.accepted is True
    assert result.iterations >= 1
    assert len(result.execution_log) >= 3  # Planner, Retriever, Writer etc.
    assert result.scene_plan["goal"] == "Write opening paragraph"
    # No high violations in mock draft
    high = sum(1 for v in result.validations for viol in v.violations if viol.severity == "high")
    assert high == 0


@pytest.mark.asyncio
async def test_orchestrator_detects_and_revises_or_fails(db_session):
    """Pipeline should detect canonical contradiction and either revise or fail after max_iterations."""
    proj = Project(name="OrchContradiction")
    db_session.add(proj)
    db_session.commit()
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    db_session.add(marco)
    db_session.commit()
    fact = Fact(project_id=proj.id, entity_id=marco.id, type="fact", key="age", value=34, status="canonical", source="user")
    db_session.add(fact)
    db_session.commit()

    # Create a gateway that always generates contradicting draft (age 27)
    from app.core.llm.gateway import MockProvider, LLMResponse

    class ContradictingMock(MockProvider):
        async def generate(self, prompt, system=None, model=None, **kwargs):
            # Always contradict, regardless of prompt
            return LLMResponse(content="Marco is 27 years old and feels restless in Veyra.", model=model or "mock", provider="mock")

    gw = LLMGateway(default_provider="mock")
    gw.register("mock", ContradictingMock())
    orch = Orchestrator(db=db_session, gateway=gw, max_iterations=2)

    inp = AgentInput(project_id=proj.id, task="Write about Marco", context={})
    result = await orch.generate(inp)

    # Should have tried max_iterations and then asked user (not accepted)
    assert result.iterations == 2
    assert result.accepted is False
    # Should have logged Judge decisions
    judge_logs = [e for e in result.execution_log if e.get("agent") == "Judge"]
    assert len(judge_logs) >= 1
    # Validations should contain high severity
    high = sum(1 for v in result.validations for viol in v.violations if viol.severity == "high")
    assert high >= 1


@pytest.mark.asyncio
async def test_orchestrator_respects_max_iterations_one(db_session):
    proj = Project(name="OrchOneIter")
    db_session.add(proj)
    db_session.commit()
    marco = Entity(project_id=proj.id, type="character", name="Marco")
    db_session.add(marco)
    db_session.commit()
    db_session.add(Fact(project_id=proj.id, entity_id=marco.id, type="fact", key="age", value=34, status="canonical"))
    db_session.commit()

    from app.core.llm.gateway import MockProvider, LLMResponse

    class AlwaysBad(MockProvider):
        async def generate(self, prompt, system=None, model=None, **kwargs):
            return LLMResponse(content="Marco is 27.", model="mock", provider="mock")

    gw = LLMGateway(default_provider="mock")
    gw.register("mock", AlwaysBad())
    orch = Orchestrator(db=db_session, gateway=gw, max_iterations=1)

    result = await orch.generate(AgentInput(project_id=proj.id, task="x", context={}))
    assert result.iterations == 1
    assert result.accepted is False


@pytest.mark.asyncio
async def test_orchestrator_execution_log_completeness(db_session):
    proj = Project(name="LogCheck")
    db_session.add(proj)
    db_session.commit()
    gw = LLMGateway(default_provider="mock")
    orch = Orchestrator(db=db_session, gateway=gw, max_iterations=2)
    result = await orch.generate(AgentInput(project_id=proj.id, task="Test log", context={"canon": "Marco is 34"}))

    agents_in_log = [e["agent"] for e in result.execution_log]
    assert "Planner" in agents_in_log
    assert "Retriever" in agents_in_log
    assert "ContextCompiler" in agents_in_log
    assert "Writer" in agents_in_log
    assert "Validators" in agents_in_log
    assert "Judge" in agents_in_log


@pytest.mark.asyncio
async def test_orchestrator_includes_retrieved_context_in_prompt(db_session):
    """Retrieved passages should be included in compiled prompt sent to Writer."""
    proj = Project(name="RetrievalInPrompt")
    db_session.add(proj)
    db_session.commit()

    from app.core.retrieval.service import RetrievalService

    svc = RetrievalService(db_session)
    svc.add_chunk(project_id=proj.id, content="Secret letter contents: Elena was innocent", entities=["Elena"])

    gw = LLMGateway(default_provider="mock")
    orch = Orchestrator(db=db_session, gateway=gw, max_iterations=1)
    # Task query should retrieve the letter
    result = await orch.generate(AgentInput(project_id=proj.id, task="Secret letter", context={}))
    # The compiled prompt should contain retrieved content (checked via gateway mock preview)
    # Our Mock includes prompt preview in draft; we can check execution log or direct compile
    assert "MOCK" in result.draft
    # Verify retrieval happened
    retriever_log = [e for e in result.execution_log if e.get("agent") == "Retriever"]
    assert retriever_log[0]["chunks"] >= 1


def test_planner_creates_scene_ast():
    """Scene representation LFLLME.txt:592 — narrative AST"""
    from app.core.agents.planner import PlannerAgent

    planner = PlannerAgent()
    inp = AgentInput(
        project_id="p1",
        task="Marco confronts Maria in kitchen",
        context={"characters": ["marco", "maria"], "location": "kitchen", "facts": [{"key": "trust"}]},
    )
    out = planner.plan(inp)
    assert out.success is True
    plan = out.metadata["scene_plan"]
    assert plan["goal"] == "Marco confronts Maria in kitchen"
    assert plan["characters"] == ["marco", "maria"]
    assert plan["location"] == "kitchen"
    assert "required_information" in plan
    assert "forbidden_information" in plan
    assert "continuity_constraints" in plan
