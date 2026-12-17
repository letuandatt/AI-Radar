"""Groq LLM Provider."""

import time
from typing import TypeVar, cast

from pydantic import BaseModel, SecretStr

from app.core.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError
from app.core.cost_tracker import CostTracker
from app.core.exceptions import TransientLLMError
from app.core.retry import retry_on_transient_error
from app.integrations.groq.groq_client import GROQ_MAX_TOKENS, create_groq_chat_model
from app.integrations.llm.attempt import invoke_sdk, measure_attempt
from app.integrations.llm.logger import LLMLogger

T = TypeVar("T", bound=BaseModel)

# Groq pricing (approximate, per 1M tokens)
GROQ_PRICING = {
    "qwen/qwen3.8-27b": {"input": 0.8, "output": 4.00},
}


class GroqProvider:
    """
    Groq LLM Provider.

    Args:
        model_name: Groq model name.
        api_key: Groq API key (from env if None).
        cost_tracker: Optional cost tracker.
        logger: Optional LLM logger.
    """

    def __init__(
        self,
        model_name: str = "qwen/qwen3.8-27b",
        api_key: SecretStr = SecretStr(""),
        cost_tracker: CostTracker | None = None,
        logger: LLMLogger | None = None,
    ) -> None:
        self._model_name = model_name
        self._cost_tracker = cost_tracker
        self._logger = logger
        self._llm = create_groq_chat_model(api_key, model=model_name)
        self._circuit_breaker = CircuitBreaker(
            failure_threshold=5,
            recovery_timeout=60.0,
            name=f"groq-{model_name}",
        )

    def _calculate_cost(self, tokens_in: int, tokens_out: int) -> float:
        """Calculate cost based on Groq pricing."""
        pricing = self._pricing()
        cost = (tokens_in / 1_000_000 * pricing["input"]) + (
            tokens_out / 1_000_000 * pricing["output"]
        )
        return cost

    def _pricing(self) -> dict[str, float]:
        """Pricing for the configured model, or the default Groq rates."""
        return GROQ_PRICING.get(self._model_name, {"input": 0.8, "output": 4.00})

    @retry_on_transient_error(
        max_retries=3,
        base_delay=0.5,
        max_delay=30.0,
        exceptions=(TransientLLMError,),
    )
    def chat(self, prompt: str, **kwargs: object) -> str:
        if not self._circuit_breaker.allow_request():
            raise CircuitBreakerOpenError(f"Groq circuit breaker is open for {self._model_name}")

        with measure_attempt(
            "groq",
            self._model_name,
            "chat",
            prompt,
            self._cost_tracker,
            self._logger,
            self._circuit_breaker,
            self._calculate_cost,
            time.monotonic(),
        ) as attempt:
            response = invoke_sdk(self._llm.invoke, prompt)
            attempt.raw = response
            attempt.text = self._content_to_str(response.content)
            return attempt.text

    @retry_on_transient_error(
        max_retries=3,
        base_delay=0.5,
        max_delay=30.0,
        exceptions=(TransientLLMError,),
    )
    def structured_chat(self, prompt: str, schema: type[T]) -> T:
        if not self._circuit_breaker.allow_request():
            raise CircuitBreakerOpenError(f"Groq circuit breaker is open for {self._model_name}")

        with measure_attempt(
            "groq",
            self._model_name,
            "structured_chat",
            prompt,
            self._cost_tracker,
            self._logger,
            self._circuit_breaker,
            self._calculate_cost,
            time.monotonic(),
        ) as attempt:
            structured = self._llm.with_structured_output(schema, include_raw=True)
            result = cast("dict[str, object]", invoke_sdk(structured.invoke, prompt))
            attempt.raw = result.get("raw")
            if result.get("parsing_error") is not None:
                raise cast(BaseException, result["parsing_error"])
            parsed = result.get("parsed")
            if not isinstance(parsed, schema):
                raise ValueError("Structured output parsing failed")
            attempt.text = parsed.model_dump_json()
            return parsed

    def get_model_name(self) -> str:
        return self._model_name

    def get_provider_name(self) -> str:
        return "groq"

    def estimate_cost(self, prompt: str) -> float:
        """Upper-bound cost estimate from prompt length + max output tokens."""
        estimated_in = len(prompt) / 4
        estimated_out = GROQ_MAX_TOKENS
        pricing = self._pricing()
        return (estimated_in / 1_000_000 * pricing["input"]) + (
            estimated_out / 1_000_000 * pricing["output"]
        )

    # ---------------------------------------
    # Private Methods
    # ---------------------------------------

    @staticmethod
    def _content_to_str(content: object) -> str:
        """Normalize LangChain content (str | list[parts]) to plain string."""
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [
                block if isinstance(block, str) else str(block.get("text", block))
                for block in content
            ]
            return "\n".join(parts)
        return str(content)
