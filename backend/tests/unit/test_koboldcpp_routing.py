import json

import httpx
import pytest

from app.core.compiler.service import ContextCompiler
from app.core.agents.contracts import AgentInput
from app.core.agents.validators import LLMValidator
from app.core.llm.gateway import KoboldCppProvider, LLMGateway


@pytest.mark.asyncio
async def test_koboldcpp_overrides_selected_roles_without_changing_embeddings(monkeypatch):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={
            "model": "qwen-test",
            "choices": [{"message": {"content": "Local completion"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 20, "completion_tokens": 3},
        })

    client_type = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: client_type(
        transport=httpx.MockTransport(handle), **kwargs,
    ))
    local = KoboldCppProvider("http://127.0.0.1:5001", "qwen-test", 8192)
    gateway = LLMGateway(koboldcpp=local, koboldcpp_roles=("writer",))
    result = await gateway.generate_for_role("Write a scene", role="writer")
    assert result.actual_provider == result.requested_provider == "koboldcpp"
    assert result.model == "qwen-test"
    assert (result.tokens_in, result.tokens_out) == (20, 3)
    assert requests[0].url.path == "/v1/chat/completions"
    assert json.loads(requests[0].content)["max_tokens"] == 2048
    assert (await gateway.generate_for_role("Review it", role="validator")).provider == "mock"
    assert len(await gateway.embed("Local embeddings remain independently routed")) == 8
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_koboldcpp_rejects_an_oversized_prompt():
    local = KoboldCppProvider("http://localhost:5001", "qwen-test", 8192)
    with pytest.raises(RuntimeError, match="context window"):
        await local.generate("word " * 9000)


def test_local_compiler_budget_scales_after_rebalancing():
    large = "context " * 10000
    output = ContextCompiler(max_prompt_tokens=4500).compile(
        canon=large, current_task="Write about a lantern", retrieved_passages=[large],
        has_relationships=False, has_previous=False, has_style_examples=False,
    )
    assert output["budget"].total <= 4500
    assert output["usage"]["total"] < 4500
    assert "Write about a lantern" in output["prompt"]


def test_koboldcpp_settings_require_a_loopback_endpoint(client):
    response = client.patch("/settings", json={"koboldcpp_base_url": "https://example.com:5001"})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_local_validator_skips_the_model_when_there_are_no_constraints(db_session):
    class NoRequestGateway:
        def uses_koboldcpp(self, role):
            return role == "validator"

        async def generate_for_role(self, *args, **kwargs):
            pytest.fail("A draft without constraints does not need a local validation call")

    validator = LLMValidator(db_session, gateway=NoRequestGateway())
    result = await validator.validate(AgentInput(project_id="empty", task="Write about a lantern", context={}), "Jun paused at a well.")
    assert result.success and not result.violations
