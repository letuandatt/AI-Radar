"""Ollama LLM Provider - wraps existing ollama_client."""

import time
from typing import TypeVar, cast

from pydantic import BaseModel

from app.core.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError
from app.core.cost_tracker import CostTracker
from app.core.exceptions import TransientLLMError
from app.core.retry import retry_on_transient_error
from app.integrations.llm.attempt import invoke_sdk, measure_attempt
from app.integrations.llm.logger import LLMLogger
from app.integrations.ollama.ollama_client import create_ollama_chat_model

T = TypeVar("T", bound=BaseModel)


class OllamaProvider:
    """
    Ollama LLM Provider.

    Wraps the existing create_ollama_chat_model() function.

    Args:
        model_name: Ollama model name (default: qwen3:4b).
        cost_tracker: Optional cost tracker.
        logger: Optional LLM logger.
    """

    def __init__(
        self,
        model_name: str = "qwen3:4b",
        cost_tracker: CostTracker | None = None,
        logger: LLMLogger | None = None,
        base_url: str = "http://localhost:11434",
    ) -> None:
        self._model_name = model_name
        self._cost_tracker = cost_tracker
        self._logger = logger
        self._llm = create_ollama_chat_model(model_name, base_url=base_url)
        self._circuit_breaker = CircuitBreaker(
            failure_threshold=5,
            recovery_timeout=60.0,
            name=f"ollama-{model_name}",
        )

    @retry_on_transient_error(
        max_retries=3,
        base_delay=0.5,
        max_delay=30.0,
        exceptions=(TransientLLMError,),
    )
    def chat(self, prompt: str, **kwargs: object) -> str:
        if not self._circuit_breaker.allow_request():
            raise CircuitBreakerOpenError(f"Ollama circuit breaker is open for {self._model_name}")

        with measure_attempt(
            "ollama",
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
            raise CircuitBreakerOpenError(f"Ollama circuit breaker is open for {self._model_name}")

        with measure_attempt(
            "ollama",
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

    @staticmethod
    def _calculate_cost(tokens_in: int, tokens_out: int) -> float:
        return 0.0

    def get_model_name(self) -> str:
        return self._model_name

    def get_provider_name(self) -> str:
        return "ollama"

    def estimate_cost(self, prompt: str) -> float:
        """Local Ollama is free — zero cost, never budget-denied."""
        return 0.0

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
