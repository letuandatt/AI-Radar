"""Grounding uses the labels in the current pack and preserves the original text."""

import pytest

from app.config.qa import QAConfig
from app.services.qa import AnswerValidationError, AnswerValidator
from tests.services.qa.test_answer_validator import draft
from tests.services.qa.test_context_validator import block, pack


@pytest.mark.parametrize(
    "markers, citations",
    [
        ("[k1]", ["K1"]),
        ("[K1][k1]", ["K1"]),
        ("[K2] and [K1]", ["K1", "K2"]),
        ("[K2]", ["K1", "K2"]),
    ],
)
def test_at_least_one_matching_marker_suffices_without_rewriting(markers, citations):
    response = draft(
        answer=f"The private report describes an updated release {markers}.",
        citation_ids=citations,
    )
    original = response.model_dump()
    AnswerValidator(QAConfig()).validate_or_raise(response, pack(block(), block(2)))
    assert response.model_dump() == original


@pytest.mark.parametrize(
    "markers, citations, code",
    [
        ("[X1]", ["K1"], "marker_unknown"),
        ("[K1] [X1]", ["K1"], "marker_unknown"),
        ("[K1] [k9]", ["K1"], "marker_unknown"),
        ("[K01]", ["K1"], "marker_unknown"),
        ("[K10]", ["K1"], "marker_unknown"),
        ("[k1]", ["k1"], "citation_unknown"),
        ("[K1]", ["[K1]"], "citation_unknown"),
        ("[k2]", ["K1"], "marker_missing"),
        ("K1", ["K1"], "marker_missing"),
    ],
)
def test_markers_and_citations_must_resolve_in_this_pack(markers, citations, code):
    response = draft(
        answer=f"The private report describes an updated release {markers}.",
        citation_ids=citations,
    )
    with pytest.raises(AnswerValidationError) as exc:
        AnswerValidator(QAConfig()).validate_or_raise(response, pack(block(), block(2)))
    assert str(exc.value) == code


def test_multi_digit_marker_resolves_without_matching_a_prefix():
    response = draft(
        answer="The tenth source describes the updated release [k10].", citation_ids=["K10"]
    )
    context = pack(*(block(i) for i in range(1, 11)))
    AnswerValidator(QAConfig(max_context_items=10)).validate(response, context)
