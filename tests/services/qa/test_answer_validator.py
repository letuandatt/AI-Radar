"""Answer validation boundaries and safe errors for generated content."""

import pytest

from app.config.qa import QAConfig
from app.services.qa.answer_validator import AnswerValidator
from app.services.qa.models import AnswerDraft, AnswerValidationError
from tests.services.qa.test_context_validator import block, pack


def draft(**changes):
    values = {
        "answer": "The private report describes an updated release [K1].",
        "citation_ids": ["K1"],
        "confidence": 0.8,
    }
    return AnswerDraft(**{**values, **changes})


@pytest.mark.parametrize(
    "changes, code",
    [
        ({"answer": "x"}, "answer_too_short"),
        ({"answer": " " * 80 + "Short [K1]"}, "answer_too_short"),
        ({"answer": "a" * 97 + "[K1]"}, "answer_too_long"),
        ({"citation_ids": []}, "citations_empty"),
        ({"citation_ids": ["K9"]}, "citation_unknown"),
        ({"citation_ids": ["K1", "private-id-2"]}, "citation_unknown"),
        ({"citation_ids": ["K1", "K1"]}, "citation_unknown"),
        ({"answer": "The private report references a missing source [K3]."}, "marker_unknown"),
        ({"answer": "The private report has no inline citations at all."}, "marker_missing"),
        ({"citation_ids": ["K2"]}, "marker_missing"),
        ({"insufficient_context": True}, "citations_empty"),
        (
            {"insufficient_context": True, "citation_ids": [], "answer": "x" * 101},
            "answer_too_long",
        ),
    ],
)
def test_errors_expose_only_a_code_and_leave_draft_intact(changes, code, caplog):
    validator = AnswerValidator(QAConfig(max_answer_chars=100))
    response = draft(**changes)
    original = response.model_dump()
    with pytest.raises(AnswerValidationError) as caught:
        validator.validate(response, pack(block(), block(2)))
    assert caught.value.code == str(caught.value) == code
    assert caught.value.args == (code,)
    assert response.model_dump() == original
    assert "private" not in caplog.text.lower()


@pytest.mark.parametrize("length", [40, 100])
def test_answer_length_limits_are_inclusive(length):
    validator = AnswerValidator(QAConfig(max_answer_chars=100))
    response = draft(answer="a" * (length - 4) + "[K1]")
    assert validator.validate(response, pack(block())) is None


def test_empty_context_takes_priority_over_other_answer_errors():
    response = AnswerDraft(confidence=0.0)
    with pytest.raises(AnswerValidationError, match="^no_context$"):
        AnswerValidator(QAConfig()).validate(response, pack())


@pytest.mark.parametrize("answer", ["", "Not enough evidence.", "x" * 100])
@pytest.mark.parametrize("context", [pack(), pack(block())])
def test_refusal_needs_no_marker_or_minimum_length(answer, context):
    response = AnswerDraft(answer=answer, confidence=0, insufficient_context=True)
    assert AnswerValidator(QAConfig(max_answer_chars=100)).validate(response, context) is None
