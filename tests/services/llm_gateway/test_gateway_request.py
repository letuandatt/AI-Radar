"""Gateway contracts and preflight checks without provider calls."""

from datetime import date, timedelta
from unittest.mock import Mock, call
from uuid import UUID

import pytest
from pydantic import BaseModel, RootModel, ValidationError

from app.integrations.llm.provider_chain import LLMProviderChain
from app.integrations.llm.usage import current_request_usage, estimate_tokens
from app.services.llm_gateway import (
    LLMGateway,
    LLMGatewayConfig,
    LLMRequest,
    LLMRequestError,
    LLMUsage,
)


class Answer(BaseModel):
    answer: str
    published: date


class ListAnswer(RootModel[list[str]]):
    pass


@pytest.fixture
def chain():
    return Mock(spec=LLMProviderChain)


def test_preserves_prompt_and_keeps_private_fields_local(chain, caplog, monkeypatch):
    caplog.set_level("DEBUG")
    clock = Mock(side_effect=[10.0, 10.125, 11.0, 11.25])
    monkeypatch.setattr("app.services.llm_gateway.gateway.monotonic", clock)
    gateway = LLMGateway(chain, LLMGatewayConfig())
    request = LLMRequest(
        prompt="  private-input\n    indented\r\n",
        metadata={"private-field": "private-value"},
        idempotency_key="private-key",
    )
    chain.chat.return_value = "private-output"
    first, second = gateway.chat(request), gateway.chat(request)
    assert chain.mock_calls == [call.chat(request.prompt)] * 2
    assert UUID(first.request_id).version == UUID(second.request_id).version == 4
    assert first.request_id != second.request_id
    assert first.created_at.utcoffset() == timedelta(0)
    assert (first.latency_ms, second.latency_ms) == (125.0, 250.0)
    assert first.request_type == "chat"
    assert first.text == "private-output"
    assert first.data is None
    tokens_in, tokens_out = estimate_tokens(request.prompt, first.text)
    assert first.usage == LLMUsage(
        tokens_in=tokens_in, tokens_out=tokens_out, cost_usd=0.0, estimated=True
    )
    assert "private-" not in repr(request) + repr(first) + caplog.text
    assert "private-key" not in first.model_dump_json()
    assert "private-field" not in first.model_dump_json()


def test_structured_result_is_json_compatible(chain, caplog):
    gateway = LLMGateway(chain, LLMGatewayConfig())
    request = LLMRequest(
        prompt="private-input", request_type="structured_chat", schema_name="Answer"
    )
    answer = Answer(answer="private-output", published=date(2026, 12, 17))
    chain.structured_chat.return_value = answer
    result = gateway.structured_chat(request, Answer)
    assert chain.mock_calls == [call.structured_chat(request.prompt, Answer)]
    assert result.request_type == "structured_chat"
    assert result.data == {"answer": "private-output", "published": "2026-12-17"}
    assert result.text == answer.model_dump_json()
    assert result.usage.tokens_out == estimate_tokens(request.prompt, result.text)[1]
    assert result.usage.estimated
    assert "private-" not in repr(result) + caplog.text


@pytest.mark.parametrize("value", [0, -1, 1.5, True])
def test_max_prompt_tokens_must_be_a_positive_integer(value):
    with pytest.raises(ValidationError):
        LLMGatewayConfig(max_prompt_tokens=value)


@pytest.mark.parametrize("limit", [2, 12_000, 50_000])
def test_input_only_at_limit_is_allowed(chain, limit):
    assert LLMGatewayConfig().max_prompt_tokens == 12_000
    gateway = LLMGateway(chain, LLMGatewayConfig(max_prompt_tokens=limit))
    chain.chat.return_value = "answer"
    prompt = "x" * (limit * 4)
    gateway.chat(LLMRequest(prompt=prompt))
    chain.chat.assert_called_once_with(prompt)


@pytest.mark.parametrize(
    "update",
    [
        {"prompt": ""},
        {"prompt": "x" * 200_001},
        {"idempotency_key": "x" * 129},
        {"schema_name": "x" * 129},
        {"metadata": {str(i): "private-marker" for i in range(17)}},
        {"metadata": {"private-marker" * 5: "ok"}},
        {"metadata": {"private-marker": "x" * 257}},
        {"metadata": {"private-marker": 12}},
        {"provider": "private-marker"},
    ],
)
def test_invalid_model_hides_input(update):
    with pytest.raises(ValidationError) as exc:
        LLMRequest.model_validate({"prompt": "private-marker", **update})
    assert "private-marker" not in str(exc.value)
    assert "input_value" not in str(exc.value)


def test_metadata_and_identifier_boundaries():
    metadata = {str(i).zfill(64): "y" * 256 for i in range(16)}
    request = LLMRequest(
        prompt="x", schema_name="s" * 128, idempotency_key="k" * 128, metadata=metadata
    )
    assert request.metadata == metadata


@pytest.mark.parametrize(
    "method,kind,name,schema",
    [
        ("chat", "structured_chat", "Answer", None),
        ("chat", "chat", "Answer", None),
        ("structured_chat", "chat", None, Answer),
        ("structured_chat", "structured_chat", None, Answer),
        ("structured_chat", "structured_chat", "Wrong", Answer),
        ("structured_chat", "structured_chat", "Answer", None),
        ("structured_chat", "structured_chat", "dict", dict),
        ("structured_chat", "structured_chat", "BaseModel", BaseModel),
        ("structured_chat", "structured_chat", "ListAnswer", ListAnswer),
    ],
)
def test_method_and_schema_are_checked_before_chain(chain, method, kind, name, schema):
    gateway = LLMGateway(chain, LLMGatewayConfig())
    request = LLMRequest(prompt="private-input", request_type=kind, schema_name=name)
    args = (request,) if method == "chat" else (request, schema)
    with pytest.raises(LLMRequestError) as exc:
        getattr(gateway, method)(*args)
    assert "private-input" not in str(exc.value)
    assert not chain.mock_calls


@pytest.mark.parametrize("prompt", [" \t\n ", "x" * 12])
@pytest.mark.parametrize("structured", [False, True])
def test_blank_and_over_limit_never_reach_chain(chain, prompt, structured):
    gateway = LLMGateway(chain, LLMGatewayConfig(max_prompt_tokens=2))
    with pytest.raises(LLMRequestError):
        if structured:
            gateway.structured_chat(
                LLMRequest(prompt=prompt, request_type="structured_chat", schema_name="Answer"),
                Answer,
            )
        else:
            gateway.chat(LLMRequest(prompt=prompt))
    assert not chain.mock_calls
    assert current_request_usage() is None


def test_mutated_request_is_revalidated_safely(chain, caplog):
    request = LLMRequest(prompt="private-input")
    request.metadata["private-marker"] = "v" * 257
    with pytest.raises(LLMRequestError) as exc:
        LLMGateway(chain, LLMGatewayConfig()).chat(request)
    assert "private-" not in str(exc.value) + caplog.text
    assert not chain.mock_calls
