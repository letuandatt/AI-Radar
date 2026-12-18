"""Exercise request identity, concurrent usage and error propagation on real chains."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

import pytest
from pydantic import BaseModel

from app.core.circuit_breaker import CircuitBreakerOpenError
from app.core.cost_tracker import CostTracker
from app.core.exceptions import (
    BudgetExceededError,
    PermanentLLMError,
    RateLimitWaitTimeoutError,
    TransientLLMError,
)
from app.integrations.llm.provider_chain import LLMProviderChain
from app.integrations.llm.usage import current_request_usage, estimate_tokens, request_scope
from app.services.llm_gateway import (
    LLMGateway,
    LLMGatewayConfig,
    LLMRequest,
    LLMRequestError,
    LLMUsage,
)
from tests.fakes.llm import FakeLLMProvider


class Answer(BaseModel):
    answer: str


def _structured(prompt: str) -> LLMRequest:
    return LLMRequest(
        prompt=prompt, request_type="structured_chat", schema_name="Answer", idempotency_key="same"
    )


@pytest.mark.parametrize("structured", [False, True])
def test_fallback_shares_identity_and_sums_only_this_request(structured):
    ids = []

    def observe(tokens_in, tokens_out, cost, estimated=False):
        usage = current_request_usage()
        assert usage is not None
        ids.append(usage.request_id)
        usage.record(tokens_in, tokens_out, cost, estimated=estimated)

    primary = FakeLLMProvider(
        default_response=TransientLLMError("busy"),
        call_hook=lambda: observe(5, 0, 0.01, estimated=True),
        provider_name="groq",
    )
    fallback = FakeLLMProvider(
        default_response=Answer(answer="ok") if structured else "ok",
        call_hook=lambda: observe(7, 3, 0.0),
        provider_name="ollama",
    )
    gateway = LLMGateway(LLMProviderChain([primary, fallback]), LLMGatewayConfig())
    responses = []
    for _ in range(2):
        if structured:
            response = gateway.structured_chat(_structured("question"), Answer)
            assert response.data == {"answer": "ok"}
        else:
            response = gateway.chat(LLMRequest(prompt="question", idempotency_key="same"))
            assert response.text == "ok"
        assert response.usage == LLMUsage(tokens_in=12, tokens_out=3, cost_usd=0.01, estimated=True)
        responses.append(response.request_id)
        assert current_request_usage() is None

    assert responses[0] != responses[1]
    assert ids == [responses[0], responses[0], responses[1], responses[1]]
    assert len(primary.calls) == len(fallback.calls) == 2


def test_interleaved_structured_calls_isolate_metered_and_estimated_usage():
    barrier = Barrier(2, timeout=5)
    tracker = CostTracker()
    seen = {}

    class MeteredFake(FakeLLMProvider):
        def structured_chat(self, prompt, schema):
            assert schema is Answer
            usage = current_request_usage()
            assert usage is not None
            seen[prompt] = usage.request_id
            barrier.wait()
            answer = schema(answer=prompt)
            if prompt == "metered":
                usage.record(91, 27, 0.02)
                tracker.track("groq", "test", 91, 27, 0.02)
            # The other caller has no measurement and needs its own estimate.
            barrier.wait()
            assert current_request_usage() is usage
            return answer

    chain = LLMProviderChain([MeteredFake()], cost_tracker=tracker)
    gateway = LLMGateway(chain, LLMGatewayConfig())

    def run(prompt):
        response = gateway.structured_chat(_structured(prompt), Answer)
        assert current_request_usage() is None
        return response

    with (
        patch.object(tracker, "snapshot", side_effect=AssertionError("shared snapshot")),
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        metered, estimated = pool.map(run, ["metered", "unmetered"])

    assert metered.request_id != estimated.request_id
    assert seen == {"metered": metered.request_id, "unmetered": estimated.request_id}
    assert metered.data == {"answer": "metered"}
    assert estimated.data == {"answer": "unmetered"}
    assert metered.usage == LLMUsage(tokens_in=91, tokens_out=27, cost_usd=0.02)
    tokens_in, tokens_out = estimate_tokens("unmetered", estimated.text)
    assert estimated.usage == LLMUsage(
        tokens_in=tokens_in, tokens_out=tokens_out, cost_usd=0.0, estimated=True
    )
    assert tracker.snapshot() == {"requests_today": 1, "tokens_today": 118, "current_cost": 0.02}


@pytest.mark.parametrize(
    "error_type",
    [
        TransientLLMError,
        PermanentLLMError,
        CircuitBreakerOpenError,
        BudgetExceededError,
        RateLimitWaitTimeoutError,
        ValueError,
    ],
)
@pytest.mark.parametrize("structured", [False, True])
def test_chain_error_propagates_once_and_restores_outer_context(error_type, structured):
    failure = error_type("failed")
    provider = FakeLLMProvider(script=[failure])
    gateway = LLMGateway(LLMProviderChain([provider]), LLMGatewayConfig())
    with request_scope() as outer:
        with pytest.raises(error_type) as exc:
            if structured:
                gateway.structured_chat(_structured("question"), Answer)
            else:
                gateway.chat(LLMRequest(prompt="question"))
        assert exc.value is failure
        assert current_request_usage() is outer
        assert len(provider.calls) == 1
    assert current_request_usage() is None


def test_identity_exists_before_preflight_and_is_cleaned_up(monkeypatch):
    ids = []

    def estimate(prompt, text):
        usage = current_request_usage()
        assert usage is not None
        ids.append(usage.request_id)
        return estimate_tokens(prompt, text)

    monkeypatch.setattr("app.services.llm_gateway.gateway.estimate_tokens", estimate)
    provider = FakeLLMProvider(default_response="ok")
    gateway = LLMGateway(LLMProviderChain([provider]), LLMGatewayConfig(max_prompt_tokens=1))
    with pytest.raises(LLMRequestError):
        gateway.chat(LLMRequest(prompt="too long"))
    assert current_request_usage() is None
    response = gateway.chat(LLMRequest(prompt="ok"))
    assert ids[0] != response.request_id
    assert ids[1:] == [response.request_id, response.request_id]
    assert provider.calls == [("chat", "ok")]
