"""Generate an answer draft through the application's shared LLM provider."""

import threading

from app.config.qa import QAConfig
from app.core.circuit_breaker import CircuitBreakerOpenError
from app.core.exceptions import (
    BudgetExceededError,
    PermanentLLMError,
    RateLimitWaitTimeoutError,
    TransientLLMError,
)
from app.core.logger import get_logger
from app.integrations.llm.provider import LLMProvider
from app.services.qa.models import AnswerDraft, QAUnavailableError

logger = get_logger(__name__)


class AnswerGenerator:
    """Bound concurrent answer calls. The shared chain owns retries and fallback."""

    def __init__(self, llm_provider: LLMProvider, config: QAConfig) -> None:
        self._provider = llm_provider
        self._semaphore = threading.BoundedSemaphore(config.max_concurrent_answers)

    def generate(self, prompt: str) -> AnswerDraft:
        """Request one structured draft. The executor checks it against the context."""
        with self._semaphore:
            try:
                draft = self._provider.structured_chat(prompt, AnswerDraft)
            except (
                BudgetExceededError,
                RateLimitWaitTimeoutError,
                TransientLLMError,
                PermanentLLMError,
                CircuitBreakerOpenError,
            ) as error:
                raise QAUnavailableError("Answer generation is unavailable") from error
            except ValueError as error:
                # Includes Pydantic validation, LangChain parsing and the plain
                # ValueError both adapters raise when no parsed object is returned.
                raise QAUnavailableError("Answer generation returned invalid output") from error

        if not isinstance(draft, AnswerDraft):
            raise QAUnavailableError("Answer generation returned invalid output")

        # A chain reports its configured primary, even if a fallback handled the call.
        logger.info(
            "event=qa_generate provider=%s model=%s prompt_chars=%d answer_chars=%d "
            "insufficient_context=%s",
            self._provider.get_provider_name(),
            self._provider.get_model_name(),
            len(prompt),
            len(draft.answer),
            draft.insufficient_context,
        )
        return draft
