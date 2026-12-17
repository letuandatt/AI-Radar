"""One content-free execution record for each QA request."""

import logging

import pytest

from app.services.qa.models import (
    AnswerDraft,
    AnswerValidationError,
    QANotFoundError,
    QAUnavailableError,
)
from tests.services.qa.test_context_validator import pack
from tests.services.qa.test_rag_executor import make_executor


def events(caplog):
    return [record for record in caplog.records if getattr(record, "event", None) == "qa_execute"]


def test_metrics_match_result_without_sensitive_text(caplog):
    executor, deps = make_executor()
    deps.analyzer.analyze.return_value = deps.analyzer.analyze.return_value.model_copy(
        update={"used_fallback": True}
    )
    question = "Private question"
    with caplog.at_level(logging.INFO):
        result = executor.execute(question, context_knowledge_id="secret-pin")
    (record,) = events(caplog)
    expected = {
        "event": "qa_execute",
        "question_chars": len(question),
        "context_items": len(result.pack.blocks),
        "context_chars": result.pack.total_chars,
        "retrieval_ms": result.retrieval_time_ms,
        "answer_ms": result.answer_time_ms,
        "answered": True,
        "fallback": True,
        "prompt_tokens_est": len(result.prompt) // 4,
    }
    assert {key: getattr(record, key) for key in expected} == expected
    assert set(record.getMessage().split()) == {f"{k}={v}" for k, v in expected.items()}
    assert type(record.prompt_tokens_est) is int and record.prompt_tokens_est >= 0
    sensitive = [
        question,
        result.analysis.normalized_query,
        result.prompt,
        result.draft.answer,
        "secret-pin",
    ]
    for block in result.pack.blocks:
        sensitive.extend([block.title, block.knowledge_id, block.source_url, block.text])
    for value in sensitive:
        assert value not in caplog.text
        assert value not in repr(vars(record))


def test_refusal_and_empty_context_are_distinguishable_on_the_same_executor(caplog):
    executor, deps = make_executor()
    deps.answer_model.generate.return_value = AnswerDraft(confidence=0, insufficient_context=True)
    with caplog.at_level(logging.INFO):
        refusal = executor.execute("first")
        deps.assembler.assemble.return_value = pack()
        empty = executor.execute("next")
    first, second = events(caplog)
    assert not first.answered and not refusal.answered
    assert first.context_items == 2 and first.prompt_tokens_est > 0
    assert not second.answered and not empty.answered
    assert not second.fallback
    assert second.question_chars == 4
    assert second.context_items == second.context_chars == second.prompt_tokens_est == 0
    assert second.answer_ms == 0.0
    deps.answer_model.generate.assert_called_once()


@pytest.mark.parametrize(
    "stage, error, expected",
    [
        ("searcher.search_ranked", QANotFoundError("missing"), QANotFoundError),
        ("answer_model.generate", RuntimeError("provider secret"), QAUnavailableError),
        (
            "answer_validator.validate_or_raise",
            AnswerValidationError("bad draft"),
            AnswerValidationError,
        ),
    ],
)
def test_failure_also_emits_one_safe_event(caplog, stage, error, expected):
    executor, deps = make_executor()
    deps.configure_mock(**{f"{stage}.side_effect": error})
    with caplog.at_level(logging.INFO), pytest.raises(expected):
        executor.execute("Private question")
    (record,) = events(caplog)
    assert not record.answered
    assert record.answer_ms >= 0 and record.retrieval_ms >= 0
    assert str(error) not in caplog.text
    assert "Private" not in caplog.text
