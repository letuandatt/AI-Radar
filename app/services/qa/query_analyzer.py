"""Convert a single user question into validated retrieval input."""

import html
import re
from collections.abc import Callable
from datetime import UTC, datetime

from langchain_core.exceptions import OutputParserException
from pydantic import ValidationError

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
from app.prompts.builder import PromptBuilder, PromptBuildError
from app.prompts.loader import PromptLoader
from app.services.qa.models import MAX_KEYWORDS, QARequestError, QueryAnalysis, QueryAnalysisOutput

logger = get_logger(__name__)

_STOPWORDS = frozenset(
    "a an and are for in is of on or the to what which with "
    "các cho có của gì là một những nào trong và về với".split()
)


def _tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[^\W_]+", text.lower())
    terms = (t for t in tokens if len(t) >= 2 and t not in _STOPWORDS)
    return list(dict.fromkeys(terms))[:MAX_KEYWORDS]


class QueryAnalyzer:
    """Analyze questions synchronously through the shared provider chain."""

    def __init__(
        self,
        llm_provider: LLMProvider,
        prompt_loader: PromptLoader,
        config: QAConfig,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._provider = llm_provider
        self._prompts = prompt_loader
        self._config = config
        self._clock = clock or (lambda: datetime.now(UTC))

    def analyze(self, question: str) -> QueryAnalysis:
        """Reject invalid requests early and preserve search when analysis is unavailable."""
        text = " ".join(question.split())
        if not text:
            raise QARequestError("Question is empty")
        if len(text) > self._config.max_question_chars:
            raise QARequestError("Question is too long")

        template = self._prompts.load("qa/query_analysis")
        if "{question}" not in template:
            raise PromptBuildError("QA prompt requires {question}")
        prompt = (
            PromptBuilder.from_string(template).with_variable("question", html.escape(text)).build()
        )
        try:
            output = self._provider.structured_chat(prompt, QueryAnalysisOutput)
            # Revalidate even if a provider returned an unchecked Pydantic instance.
            checked = QueryAnalysisOutput.model_validate(output.model_dump())
            if len(checked.normalized_query) > self._config.max_question_chars:
                raise PermanentLLMError("Normalized query exceeds configured length")
        except (
            TransientLLMError,
            PermanentLLMError,
            CircuitBreakerOpenError,
            BudgetExceededError,
            RateLimitWaitTimeoutError,
            OutputParserException,
            ValidationError,
        ) as exc:
            # Exceptions may contain the entire user prompt or model response.
            logger.warning("Using query analysis fallback (%s)", type(exc).__name__)
            fields = {"normalized_query": text, "keywords": _tokenize(text), "used_fallback": True}
        else:
            fields = checked.model_dump()

        return QueryAnalysis.model_validate(
            {**fields, "question": text, "analyzed_at": self._clock()}, context=self._config
        )
