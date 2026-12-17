"""Single-turn RAG contract with isolated dependencies and a deterministic clock."""

from datetime import UTC, datetime
from unittest.mock import Mock, call, patch

import pytest
from pydantic import ValidationError

from app.config.qa import QAConfig
from app.services.qa.models import (
    AnswerDraft,
    AnswerValidationError,
    ContextValidationError,
    QANotFoundError,
    QARequestError,
    QAUnavailableError,
    QueryAnalysis,
)
from app.services.qa.rag_executor import RAGExecutor
from app.services.repository.browse_models import BrowseQuery
from tests.services.qa.test_context_selector import ranked_item
from tests.services.qa.test_context_validator import block, pack


def make_executor(*, answer_validator=None):
    deps = Mock()
    deps.analyzer.analyze.return_value = QueryAnalysis(
        question="Private question",
        normalized_query="search terms",
        analyzed_at=datetime(2026, 12, 17, tzinfo=UTC),
    )
    rows = [ranked_item(1), ranked_item(2)]
    deps.searcher.search_ranked.return_value = rows
    deps.selector.select.return_value = rows.copy()
    deps.assembler.assemble.return_value = pack(block(), block(2))
    deps.prompt_factory.build.return_value = "Private prompt [K1] [K2]"
    deps.answer_model.generate.return_value = AnswerDraft(
        answer="Private answer based on both sources [K1] and [K2].",
        citation_ids=["K1", "K2"],
        confidence=0.8,
    )
    executor = RAGExecutor(
        deps.analyzer,
        deps.searcher,
        deps.selector,
        deps.assembler,
        deps.context_validator,
        deps.prompt_factory,
        deps.answer_model,
        deps.answer_validator if answer_validator is None else answer_validator,
        QAConfig(max_top_k=10),
    )
    return executor, deps


def test_one_pass_in_order_with_clamped_limit_and_original_pin():
    executor, deps = make_executor()
    filters = BrowseQuery(source_types=["rss"])
    with patch("app.services.qa.rag_executor.perf_counter", side_effect=[1, 1.1, 1.4, 1.5, 1.8]):
        result = executor.execute(
            "  Private question ", filters=filters, top_k=50, context_knowledge_id="pin"
        )
    assert result.answered
    assert result.draft.citation_ids == ["K1", "K2"]
    assert result.prompt == "Private prompt [K1] [K2]"
    assert result.retrieval_time_ms == pytest.approx(100)
    assert result.context_time_ms == pytest.approx(400)
    assert result.answer_time_ms == pytest.approx(300)
    assert deps.mock_calls == [
        call.analyzer.analyze("  Private question "),
        call.searcher.search_ranked(
            result.analysis, filters=filters, top_k=10, context_knowledge_id="pin"
        ),
        call.selector.select(deps.searcher.search_ranked.return_value),
        call.assembler.assemble(
            deps.selector.select.return_value,
            question="Private question",
            pinned_knowledge_id="pin",
        ),
        call.context_validator.validate(result.pack),
        call.prompt_factory.build(result.analysis, result.pack),
        call.answer_model.generate(result.prompt),
        call.answer_validator.validate_or_raise(result.draft, result.pack),
    ]
    assert "Private" not in repr(result)


@pytest.mark.parametrize("top_k", [None, 1, 10])
def test_passes_through_normal_limits_and_nonnegative_timings(top_k):
    executor, deps = make_executor()
    result = executor.execute("question", top_k=top_k)
    deps.searcher.search_ranked.assert_called_once_with(
        result.analysis, filters=None, top_k=top_k, context_knowledge_id=None
    )
    assert 0 <= result.retrieval_time_ms <= result.context_time_ms
    assert result.answer_time_ms >= 0


@pytest.mark.parametrize("value", [False, 0, -1, 2.5, "2"])
def test_invalid_limit_rejected_before_analysis(value):
    executor, deps = make_executor()
    with pytest.raises(QARequestError):
        executor.execute("question", top_k=value)
    deps.analyzer.analyze.assert_not_called()


def test_no_usable_context_never_builds_prompt_or_calls_answer_model():
    executor, deps = make_executor()
    deps.assembler.assemble.return_value = pack()
    result = executor.execute("question")
    assert not result.answered and result.prompt == ""
    assert result.draft == AnswerDraft(confidence=0.0, insufficient_context=True)
    assert result.answer_time_ms == 0.0
    deps.context_validator.validate.assert_called_once_with(result.pack)
    deps.prompt_factory.build.assert_not_called()
    deps.answer_model.generate.assert_not_called()
    deps.answer_validator.validate_or_raise.assert_not_called()


def test_invalid_context_propagates_without_generation():
    executor, deps = make_executor()
    error = ContextValidationError("Context invalid: budget")
    deps.context_validator.validate.side_effect = error
    with pytest.raises(ContextValidationError) as caught:
        executor.execute("question")
    assert caught.value is error
    deps.prompt_factory.build.assert_not_called()
    deps.answer_model.generate.assert_not_called()


@pytest.mark.parametrize("stage", ["searcher.search_ranked", "assembler.assemble"])
def test_missing_pin_is_not_an_empty_result(stage):
    executor, deps = make_executor()
    error = QANotFoundError("Missing pin")
    deps.configure_mock(**{f"{stage}.side_effect": error})
    with pytest.raises(QANotFoundError) as caught:
        executor.execute("question", context_knowledge_id="missing")
    assert caught.value is error
    deps.answer_model.generate.assert_not_called()


def test_unexpected_model_failure_is_sanitized_and_never_retried(caplog):
    executor, deps = make_executor()
    error = RuntimeError("secret provider detail")
    deps.answer_model.generate.side_effect = error
    with pytest.raises(QAUnavailableError, match="^Answer generation failed$") as caught:
        executor.execute("Private question")
    assert caught.value.__cause__ is error
    assert "RuntimeError" in caplog.text
    assert "secret" not in caplog.text and "Private" not in caplog.text
    deps.answer_model.generate.assert_called_once()
    deps.answer_validator.validate_or_raise.assert_not_called()


@pytest.mark.parametrize("error", [QAUnavailableError("busy"), KeyboardInterrupt(), SystemExit(1)])
def test_known_errors_and_process_interrupts_are_preserved(error):
    executor, deps = make_executor()
    deps.answer_model.generate.side_effect = error
    with pytest.raises(type(error)) as caught:
        executor.execute("question")
    assert caught.value is error
    deps.answer_model.generate.assert_called_once()


def test_only_answer_generation_errors_are_mapped():
    executor, deps = make_executor()
    deps.prompt_factory.build.side_effect = RuntimeError("template error")
    with pytest.raises(RuntimeError, match="template error"):
        executor.execute("question")
    deps.answer_model.generate.assert_not_called()


def test_answer_validation_failure_propagates():
    executor, deps = make_executor()
    error = AnswerValidationError("marker_missing")
    deps.answer_validator.validate_or_raise.side_effect = error
    with pytest.raises(AnswerValidationError) as caught:
        executor.execute("question")
    assert caught.value is error


@pytest.mark.parametrize(
    "values",
    [
        {"confidence": -0.1},
        {"confidence": 1.1},
        {"confidence": float("nan")},
        {"citation_ids": ["K1"] * 9},
        {"answer": "x" * 4001},
        {"unknown": "field"},
    ],
)
def test_draft_schema_bounds(values):
    with pytest.raises(ValidationError):
        AnswerDraft.model_validate({"confidence": 0.5, **values})


def test_ollama_schema_requires_every_answer_field_even_with_local_defaults():
    schema = AnswerDraft.model_json_schema()
    assert (
        set(schema["required"])
        == set(schema["properties"])
        == {
            "answer",
            "citation_ids",
            "confidence",
            "insufficient_context",
        }
    )
    refusal = AnswerDraft(confidence=0.0, insufficient_context=True)
    assert refusal.answer == "" and refusal.citation_ids == []
