"""Validator L2 feature-flagged LLM validator — structured output, no prose."""

import pytest
from unittest.mock import AsyncMock, MagicMock

from app.core.agents.validators import LLMValidator
from app.core.agents.contracts import AgentInput
from app.config import settings


@pytest.mark.asyncio
async def test_llm_validator_disabled_by_default(db_session):
    # Default flag false → no violations, success
    settings.validator_v2 = False
    v = LLMValidator(db_session)
    inp = AgentInput(project_id="proj1", task="test", context={})
    out = await v.validate(inp, "Marco was 35")
    assert out.success is True
    assert out.violations == []
    assert "disabled" in out.content.lower()


@pytest.mark.asyncio
async def test_llm_validator_enabled_returns_structured(db_session):
    settings.validator_v2 = True
    # Mock gateway to return structured JSON
    mock_gateway = MagicMock()
    mock_resp = MagicMock()
    mock_resp.content = '{"verdict": "violation", "confidence": 0.91, "violations": [{"type": "LOCKED_FACT_CONFLICT", "claim": "Marco was 35", "expected": "Marco.age=34 locked", "evidence_ids": ["fact#91"], "severity": "high"}]}'
    mock_resp.model = "mock-validator"
    mock_gateway.generate_for_role = AsyncMock(return_value=mock_resp)
    v = LLMValidator(db_session, gateway=mock_gateway)
    inp = AgentInput(project_id="proj1", task="test", context={})
    out = await v.validate(inp, "Marco was 35")
    assert len(out.violations) == 1
    assert out.violations[0].type == "LOCKED_FACT_CONFLICT"
    assert out.violations[0].severity == "high"
    assert out.success is False
    assert out.violations[0].confidence == 0.91
    settings.validator_v2 = False


@pytest.mark.asyncio
async def test_llm_validator_malformed_json_is_explicit_failure(db_session):
    settings.validator_v2 = True
    mock_gateway = MagicMock()
    mock_resp = MagicMock()
    mock_resp.content = "not json at all"
    mock_resp.model = "mock"
    mock_gateway.generate_for_role = AsyncMock(return_value=mock_resp)
    v = LLMValidator(db_session, gateway=mock_gateway)
    inp = AgentInput(project_id="proj1", task="test", context={})
    out = await v.validate(inp, "draft")
    # Malformed validator output must not be reported as a successful validation.
    assert out.success is False
    assert len(out.violations) == 1
    assert "no parseable JSON" in out.content
    settings.validator_v2 = False


@pytest.mark.asyncio
async def test_llm_validator_character_and_citation_violations(db_session):
    settings.validator_v2 = True
    mock_gateway = MagicMock()
    mock_resp = MagicMock()
    mock_resp.content = '{"verdict": "violation", "confidence": 0.88, "violations": [{"type": "CHARACTER_KNOWLEDGE", "claim": "Marco knows the code", "expected": "Marco lacks knowledge of code", "evidence_ids": ["fact#1"], "severity": "high"}, {"type": "CITATION_MISSING", "claim": "We prove P=NP", "expected": "Source citation required", "evidence_ids": [], "severity": "medium"}]}'
    mock_resp.model = "mock-validator"
    mock_gateway.generate_for_role = AsyncMock(return_value=mock_resp)
    v = LLMValidator(db_session, gateway=mock_gateway)
    inp = AgentInput(
        project_id="proj1",
        task="test",
        context={"character_state": {"Marco": {"lacks_knowledge": ["the code"]}}},
    )
    out = await v.validate(inp, "Marco told Elena the secret code.")
    assert out.success is False
    assert len(out.violations) == 2
    types = {viol.type for viol in out.violations}
    assert "CHARACTER_KNOWLEDGE" in types
    assert "CITATION_MISSING" in types
    # Verify prompt included character constraints
    prompt_sent = mock_gateway.generate_for_role.call_args[0][0]
    assert "Marco must NOT know: the code" in prompt_sent
    settings.validator_v2 = False
