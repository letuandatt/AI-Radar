"""Offline QA turns through the shared chain, prompt factory and both validators."""

import logging
from unittest.mock import Mock

import pytest

from app.config.qa import QAConfig
from app.core.exceptions import RateLimitWaitTimeoutError, TransientLLMError
from app.integrations.llm.provider_chain import LLMProviderChain
from app.prompts.loader import PromptLoader
from app.services.qa import (
    AnswerValidationError,
    AnswerValidator,
    ContextSelector,
    ContextValidator,
    QAUnavailableError,
    QueryAnalysisOutput,
    QueryAnalyzer,
    SemanticSearcher,
)
from app.services.qa.answer_generator import AnswerGenerator
from app.services.qa.models import AnswerDraft
from app.services.qa.qa_prompt import QAPromptFactory
from app.services.qa.rag_executor import RAGExecutor
from tests.fakes.llm import FakeLLMProvider, make_qa_provider
from tests.services.qa.test_context_assembler import article, assembler_for
from tests.services.qa.test_context_selector import ranked_item

QUESTION = "What changed in the latest release?"


def answer():
    return AnswerDraft(
        answer="The release adds offline support for local search [K1].",
        citation_ids=["K1"],
        confidence=0.88,
    )


def build_executor(outcome, *, fallback=None):
    config = QAConfig()
    loader = PromptLoader()
    provider = make_qa_provider("latest release", outcome)
    chain = LLMProviderChain([provider] if fallback is None else [provider, fallback])
    searcher = Mock(spec=SemanticSearcher)
    searcher.search_ranked.return_value = [ranked_item(1), ranked_item(2)]
    assembler, _ = assembler_for(
        article(1, "Local search now supports offline use."),
        article(2, "The new release also supports offline search on mobile."),
    )
    executor = RAGExecutor(
        QueryAnalyzer(chain, loader, config),
        searcher,
        ContextSelector(config),
        assembler,
        ContextValidator(config),
        QAPromptFactory(loader, config),
        AnswerGenerator(chain, config),
        AnswerValidator(config),
        config,
    )
    return executor, provider, searcher


def assert_single_turn(provider, result):
    assert provider.schemas == [QueryAnalysisOutput, AnswerDraft]
    assert len(provider.calls) == 2
    assert provider.calls[1] == ("structured_chat", result.prompt)
    assert result.analysis.normalized_query == "latest release"
    assert 0 <= result.retrieval_time_ms <= result.context_time_ms
    assert result.answer_time_ms >= 0
    assert [block.label for block in result.pack.blocks] == ["K1", "K2"]
    for block in result.pack.blocks:
        assert f"[{block.label}] {block.title}" in result.prompt
        assert block.knowledge_id not in result.prompt


def test_two_blocks_produce_a_valid_cited_answer():
    draft = answer()
    executor, provider, _ = build_executor(draft)
    result = executor.execute(QUESTION)
    assert_single_turn(provider, result)
    assert result.answered and result.draft is draft
    assert result.draft.citation_ids == [result.pack.blocks[0].label]


def test_refusal_is_not_retried_or_replaced():
    refusal = AnswerDraft(confidence=0.0, insufficient_context=True)
    executor, provider, _ = build_executor(refusal)
    result = executor.execute(QUESTION)
    assert_single_turn(provider, result)
    assert not result.answered and result.draft is refusal
    assert result.draft.citation_ids == []


@pytest.mark.parametrize("kind", [TransientLLMError, RateLimitWaitTimeoutError])
def test_unavailable_provider_propagates_once_without_leaking_content(kind, caplog):
    failure = kind("private failure details")
    executor, provider, _ = build_executor(failure)
    with caplog.at_level(logging.DEBUG), pytest.raises(QAUnavailableError) as caught:
        executor.execute(QUESTION)
    assert str(caught.value) == "Answer generation is unavailable"
    assert caught.value.__cause__ is failure
    assert provider.schemas == [QueryAnalysisOutput, AnswerDraft]
    assert len(provider.calls) == 2
    assert QUESTION not in caplog.text and str(failure) not in caplog.text


def test_pinned_item_becomes_k1_without_sending_the_internal_id():
    executor, provider, searcher = build_executor(answer())
    result = executor.execute(QUESTION, context_knowledge_id="id-2")
    assert_single_turn(provider, result)
    searcher.search_ranked.assert_called_once_with(
        result.analysis, filters=None, top_k=None, context_knowledge_id="id-2"
    )
    assert [b.knowledge_id for b in result.pack.blocks] == ["id-2", "id-1"]
    assert result.draft.citation_ids == ["K1"]
    assert result.answered


def test_empty_retrieval_only_calls_query_analysis():
    executor, provider, searcher = build_executor(answer())
    searcher.search_ranked.return_value = []
    result = executor.execute(QUESTION)
    assert provider.schemas == [QueryAnalysisOutput]
    assert len(provider.calls) == 1
    assert not result.answered and result.draft.insufficient_context
    assert result.prompt == "" and result.answer_time_ms == 0


def test_chain_owns_fallback_and_reuses_the_same_prompt():
    draft = answer()
    fallback = FakeLLMProvider(script=[draft], provider_name="backup")
    executor, provider, _ = build_executor(TransientLLMError("busy"), fallback=fallback)
    result = executor.execute(QUESTION)
    assert_single_turn(provider, result)
    assert fallback.schemas == [AnswerDraft]
    assert fallback.calls == [("structured_chat", result.prompt)]
    assert result.answered and result.draft is draft


def test_invalid_citation_still_reaches_the_answer_validator():
    draft = answer().model_copy(update={"citation_ids": ["K9"]})
    executor, provider, _ = build_executor(draft)
    with pytest.raises(AnswerValidationError, match="^citation_unknown$"):
        executor.execute(QUESTION)
    assert provider.schemas == [QueryAnalysisOutput, AnswerDraft]
