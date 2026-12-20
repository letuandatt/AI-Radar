"""Preflight and response normalization around an existing provider chain."""

from datetime import UTC, datetime
from time import monotonic
from typing import TypeVar

from pydantic import BaseModel, PydanticUserError, ValidationError

from app.core.exceptions import LLMRequestError
from app.core.metrics import active, measure
from app.integrations.llm.provider_chain import LLMProviderChain
from app.integrations.llm.usage import RequestUsage, estimate_tokens, request_scope
from app.services.llm_gateway.models import (
    LLMGatewayConfig,
    LLMRequest,
    LLMResponse,
    LLMUsage,
    RequestType,
)

T = TypeVar("T", bound=BaseModel)


def _preflight(
    request: LLMRequest, method: RequestType, schema: type[BaseModel] | None, limit: int
) -> LLMRequest:
    # model_copy(update=...) and nested dict mutations can bypass initial validation.
    try:
        request = LLMRequest.model_validate(request)
    except ValidationError:
        raise LLMRequestError("Invalid LLM request") from None
    if request.request_type != method:
        raise LLMRequestError("Mismatched request_type")
    if not request.prompt.strip():
        raise LLMRequestError("Blank prompt")
    if method == "chat":
        if request.schema_name is not None:
            raise LLMRequestError("Unexpected schema_name")
    else:
        if (
            not isinstance(schema, type)
            or not issubclass(schema, BaseModel)
            or schema is BaseModel
            or request.schema_name != schema.__name__
        ):
            raise LLMRequestError("Missing or incompatible schema")
        try:
            shape = schema.model_json_schema(mode="serialization")
        except (PydanticUserError, ValueError, TypeError):
            raise LLMRequestError("Invalid response schema") from None
        if "$ref" in shape:
            shape = shape.get("$defs", {}).get(shape["$ref"].split("/")[-1], {})
        if shape.get("type") != "object":
            raise LLMRequestError("Expected an object schema")
    tokens_in, _ = estimate_tokens(request.prompt, "")
    if tokens_in > limit:
        raise LLMRequestError("Prompt exceeds LLM_MAX_PROMPT_TOKENS")
    return request


def _response_usage(usage: RequestUsage, prompt: str, text: str) -> LLMUsage:
    if usage.attempts:
        return LLMUsage(
            tokens_in=usage.tokens_in,
            tokens_out=usage.tokens_out,
            cost_usd=usage.cost_usd,
            estimated=usage.estimated,
        )
    # No adapter measurements yet. Zero is a placeholder for unknown cost.
    tokens_in, tokens_out = estimate_tokens(prompt, text)
    return LLMUsage(tokens_in=tokens_in, tokens_out=tokens_out, cost_usd=0.0, estimated=True)


class LLMGateway:
    """Validate one request and delegate retry, fallback and budgets to the existing chain."""

    def __init__(self, chain: LLMProviderChain, config: LLMGatewayConfig) -> None:
        self._chain = chain
        self._config = config

    def chat(self, request: LLMRequest) -> LLMResponse:
        """Submit a plain-text prompt without forwarding caller metadata."""
        return self._execute(request, "chat", None)

    def structured_chat(self, request: LLMRequest, schema: type[T]) -> LLMResponse:
        """Submit a prompt with an explicitly supplied Pydantic object schema."""
        return self._execute(request, "structured_chat", schema)

    def _execute(
        self, request: LLMRequest, method: RequestType, schema: type[BaseModel] | None
    ) -> LLMResponse:
        with measure("llm", {"request_type": method}), request_scope() as usage:
            started = monotonic()
            created_at = datetime.now(UTC)
            request = _preflight(request, method, schema, self._config.max_prompt_tokens)
            data = None
            if schema is None:
                text = self._chain.chat(request.prompt)
            else:
                result = self._chain.structured_chat(request.prompt, schema)
                if not isinstance(result, schema):
                    raise ValueError("Unexpected structured response type")
                text = result.model_dump_json()
                data = result.model_dump(mode="json")
                if not isinstance(data, dict):
                    raise ValueError("Expected a structured response object")
            result_usage = _response_usage(usage, request.prompt, text)
            for direction, total in (
                ("in", result_usage.tokens_in),
                ("out", result_usage.tokens_out),
            ):
                active.get().increment("llm_tokens_total", dict(direction=direction), total)
            return LLMResponse(
                request_id=usage.request_id,
                request_type=method,
                text=text,
                data=data,
                usage=result_usage,
                latency_ms=(monotonic() - started) * 1000,
                created_at=created_at,
            )
