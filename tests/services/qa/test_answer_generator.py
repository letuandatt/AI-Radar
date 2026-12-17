"""Single-call answer generation, provider errors, privacy and concurrency."""

import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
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
from app.services.qa.answer_generator import AnswerGenerator
from app.services.qa.models import AnswerDraft, AnswerModel, QAUnavailableError
from tests.fakes.llm import FakeLLMProvider

PROMPT = "Private prompt with unpublished evidence."


def answer():
    return AnswerDraft(
        answer="The private answer refers to the first source [K1].",
        citation_ids=["K1"],
        confidence=0.9,
    )


@pytest.mark.parametrize(
    "response", [answer(), AnswerDraft(confidence=0, insufficient_context=True)]
)
def test_one_structured_call_returns_original_draft_and_logs_only_metadata(response, caplog):
    provider = FakeLLMProvider(script=[response])
    generator: AnswerModel = AnswerGenerator(provider, QAConfig())
    with caplog.at_level(logging.INFO, logger="app.services.qa.answer_generator"):
        assert generator.generate(PROMPT) is response

    assert provider.calls == [("structured_chat", PROMPT)]
    assert provider.schemas == [AnswerDraft]
    (record,) = caplog.records
    assert record.getMessage() == (
        f"event=qa_generate provider=fake model=fake-model prompt_chars={len(PROMPT)} "
        f"answer_chars={len(response.answer)} insufficient_context={response.insufficient_context}"
    )
    assert PROMPT not in repr(vars(record))
    if response.answer:
        assert response.answer not in repr(vars(record))


@pytest.mark.parametrize(
    "kind",
    [
        TransientLLMError,
        PermanentLLMError,
        CircuitBreakerOpenError,
        BudgetExceededError,
        RateLimitWaitTimeoutError,
    ],
)
def test_provider_failure_is_safe_and_does_not_retry(kind, caplog):
    error = kind("secret provider details")
    provider = FakeLLMProvider(script=[error])
    generator = AnswerGenerator(provider, QAConfig())
    with caplog.at_level(logging.DEBUG), pytest.raises(QAUnavailableError) as caught:
        generator.generate(PROMPT)
    assert str(caught.value) == "Answer generation is unavailable"
    assert caught.value.__cause__ is error
    assert provider.calls == [("structured_chat", PROMPT)]
    assert "secret" not in caplog.text and PROMPT not in caplog.text


def test_validation_error_keeps_cause_without_exposing_response(caplog):
    with pytest.raises(ValidationError) as invalid:
        AnswerDraft.model_validate({"confidence": "secret output"})
    provider = FakeLLMProvider(script=[invalid.value])
    with caplog.at_level(logging.DEBUG), pytest.raises(QAUnavailableError) as caught:
        AnswerGenerator(provider, QAConfig()).generate(PROMPT)
    assert str(caught.value) == "Answer generation returned invalid output"
    assert caught.value.__cause__ is invalid.value
    assert provider.calls == [("structured_chat", PROMPT)]
    assert "secret" not in caplog.text and PROMPT not in caplog.text


@pytest.mark.parametrize(
    "bad_output",
    [
        OutputParserException("secret"),
        ValueError("Structured output parsing failed"),
        None,
        {"answer": "secret"},
    ],
)
def test_invalid_provider_output_is_rejected(bad_output):
    provider = FakeLLMProvider(script=[bad_output])
    with pytest.raises(QAUnavailableError, match="^Answer generation returned invalid output$"):
        AnswerGenerator(provider, QAConfig()).generate(PROMPT)
    assert provider.calls == [("structured_chat", PROMPT)]


def test_one_slot_serializes_calls_and_releases_after_failure():
    first_entered, release_first = Event(), Event()
    second_started, second_entered = Event(), Event()

    def on_call():
        if first_entered.is_set():
            second_entered.set()
        else:
            first_entered.set()
            assert release_first.wait(timeout=5)

    response = answer()
    provider = FakeLLMProvider(script=[TransientLLMError("busy"), response], call_hook=on_call)
    generator = AnswerGenerator(provider, QAConfig(max_concurrent_answers=1))

    def second_call():
        second_started.set()
        return generator.generate("second")

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(generator.generate, "first")
        try:
            assert first_entered.wait(timeout=5)
            second = pool.submit(second_call)
            assert second_started.wait(timeout=5)
            assert not second_entered.wait(timeout=0.1)
        finally:
            release_first.set()
        with pytest.raises(QAUnavailableError):
            first.result(timeout=5)
        assert second.result(timeout=5) is response
    assert second_entered.is_set()
    assert provider.calls == [("structured_chat", "first"), ("structured_chat", "second")]


def test_default_limit_allows_two_simultaneous_calls():
    both_inside = Barrier(2, timeout=5)
    response = answer()
    provider = FakeLLMProvider(default_response=response, call_hook=both_inside.wait)
    generator = AnswerGenerator(provider, QAConfig())
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(generator.generate, ["first", "second"]))
    assert all(result is response for result in results)
