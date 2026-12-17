"""Exercise the real answer validator at the executor boundary."""

import logging

import pytest

from app.config.qa import QAConfig
from app.services.qa import AnswerValidationError, AnswerValidator
from app.services.qa.models import AnswerDraft
from tests.services.qa.test_answer_validator import draft
from tests.services.qa.test_rag_executor import make_executor


@pytest.mark.parametrize(
    "response, code",
    [
        (draft(citation_ids=["K9"]), "citation_unknown"),
        (draft(answer="The private report references another source [K9]."), "marker_unknown"),
        (draft(citation_ids=["K2"]), "marker_missing"),
        (draft(insufficient_context=True), "citations_empty"),
    ],
)
def test_invalid_draft_propagates_without_retry_or_silent_refusal(response, code, caplog):
    executor, deps = make_executor(answer_validator=AnswerValidator(QAConfig()))
    deps.answer_model.generate.return_value = response
    with caplog.at_level(logging.INFO), pytest.raises(AnswerValidationError) as exc:
        executor.execute("Private question")
    assert str(exc.value) == code
    deps.answer_model.generate.assert_called_once()
    (event,) = [r for r in caplog.records if getattr(r, "event", None) == "qa_execute"]
    assert event.answered is False
    assert response.answer not in caplog.text


@pytest.mark.parametrize(
    "response, answered",
    [
        (draft(), True),
        (
            AnswerDraft(answer="Insufficient evidence.", confidence=0, insufficient_context=True),
            False,
        ),
    ],
)
def test_valid_answer_and_explicit_refusal_return_the_original_draft(response, answered):
    executor, deps = make_executor(answer_validator=AnswerValidator(QAConfig()))
    deps.answer_model.generate.return_value = response
    result = executor.execute("Private question")
    assert result.answered is answered
    assert result.draft is response
    deps.answer_model.generate.assert_called_once_with(result.prompt)
