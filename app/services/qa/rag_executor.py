"""Synchronous orchestration of retrieval, context construction and one answer attempt."""

from time import perf_counter
from typing import Protocol

from app.config.qa import QAConfig
from app.core.logger import get_logger
from app.services.qa.context_assembler import ContextAssembler
from app.services.qa.context_selector import ContextSelector
from app.services.qa.context_validator import ContextValidator
from app.services.qa.models import (
    AnswerDraft,
    AnswerModel,
    ContextPack,
    QAError,
    QARequestError,
    QAUnavailableError,
    RAGResult,
)
from app.services.qa.qa_prompt import QAPromptFactory
from app.services.qa.query_analyzer import QueryAnalyzer
from app.services.qa.semantic_searcher import SemanticSearcher
from app.services.repository.browse_models import BrowseQuery

logger = get_logger(__name__)


class _AnswerValidator(Protocol):
    """Validate a draft against the exact pack used for generation."""

    def validate(self, draft: AnswerDraft, pack: ContextPack) -> None: ...


class RAGExecutor:
    """Run a single QA request. Providers own retries and concurrency limits."""

    def __init__(
        self,
        analyzer: QueryAnalyzer,
        searcher: SemanticSearcher,
        selector: ContextSelector,
        assembler: ContextAssembler,
        context_validator: ContextValidator,
        prompt_factory: QAPromptFactory,
        answer_model: AnswerModel,
        answer_validator: _AnswerValidator,
        config: QAConfig,
    ) -> None:
        self._analyzer = analyzer
        self._searcher = searcher
        self._selector = selector
        self._assembler = assembler
        self._context_validator = context_validator
        self._prompt_factory = prompt_factory
        self._answer_model = answer_model
        self._answer_validator = answer_validator
        self._config = config

    def execute(
        self,
        question: str,
        *,
        filters: BrowseQuery | None = None,
        top_k: int | None = None,
        context_knowledge_id: str | None = None,
    ) -> RAGResult:
        """Retrieve evidence and generate a draft only when usable context exists."""
        start = perf_counter()
        if top_k is not None:
            if type(top_k) is not int or top_k < 1:
                raise QARequestError("top_k must be a positive integer")
            top_k = min(top_k, self._config.max_top_k)
        analysis = self._analyzer.analyze(question)
        ranked = self._searcher.search_ranked(
            analysis, filters=filters, top_k=top_k, context_knowledge_id=context_knowledge_id
        )
        retrieval_ms = (perf_counter() - start) * 1000

        selected = self._selector.select(ranked)
        pack = self._assembler.assemble(
            selected, question=analysis.question, pinned_knowledge_id=context_knowledge_id
        )
        self._context_validator.validate(pack)
        context_ms = (perf_counter() - start) * 1000

        if pack.is_empty():
            prompt = ""
            draft = AnswerDraft(confidence=0.0, insufficient_context=True)
            answer_ms = 0.0
        else:
            prompt = self._prompt_factory.build(analysis, pack)
            answer_start = perf_counter()
            draft = self._generate(prompt)
            answer_ms = (perf_counter() - answer_start) * 1000
            self._answer_validator.validate(draft, pack)

        return RAGResult(
            analysis=analysis,
            pack=pack,
            prompt=prompt,
            draft=draft,
            retrieval_time_ms=retrieval_ms,
            context_time_ms=context_ms,
            answer_time_ms=answer_ms,
        )

    def _generate(self, prompt: str) -> AnswerDraft:
        try:
            return self._answer_model.generate(prompt)
        except QAError:
            raise
        except Exception as exc:
            logger.error("Answer generation failed: %s", type(exc).__name__)
            raise QAUnavailableError("Answer generation failed") from exc
