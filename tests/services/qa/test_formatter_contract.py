"""Stable internal QA JSON without the prompt or uncited evidence."""

from dataclasses import replace

import pytest
from pydantic import ValidationError

from app.config.qa import QAConfig
from app.services.qa.formatter import AnswerFormatter
from app.services.qa.models import AnswerDraft, QAAnswer
from tests.services.qa.test_formatter import make_result


def test_answer_json_snapshot_and_round_trip():
    result = make_result()
    answer = AnswerFormatter(QAConfig()).format(result)
    payload = answer.model_dump(mode="json")
    assert payload == {
        "question": "What changed?",
        "status": "answered",
        "answer": "The release enables offline search on mobile [K1].",
        "citations": [
            {
                "label": "K1",
                "knowledge_id": "private-id-1",
                "title": "Release notes",
                "source_url": "https://example.org/news?part=1&sort=desc",
                "source_type": "rss",
                "source_name": "News",
                "published_at": "2026-12-01T00:00:00Z",
                "relevance_score": 0.81234,
            }
        ],
        "confidence": 0.87654,
        "context_items": 2,
        "retrieval_time_ms": 15.24,
        "answer_time_ms": 601.23,
    }
    serialized = answer.model_dump_json()
    for private in (result.prompt, result.pack.context_hash, result.pack.blocks[1].knowledge_id):
        assert private not in serialized
    assert QAAnswer.model_validate(payload) == answer
    assert QAAnswer.model_validate_json(serialized) == answer


def test_formatting_twice_keeps_normalized_output_and_original_draft_stable():
    formatter = AnswerFormatter(QAConfig())
    result = make_result("**Tìm kiếm**\r\n\r\n\r\n<b>Ngoại tuyến</b> [k2] [k1].", ("K2", "K1"))
    original = result.draft.model_dump()
    first = formatter.format(result)
    assert first.answer == "**Tìm kiếm**\n\nNgoại tuyến [K2] [K1]."
    assert formatter.format(result).model_dump_json() == first.model_dump_json()
    normalized = replace(result, draft=result.draft.model_copy(update={"answer": first.answer}))
    assert formatter.format(normalized) == first
    assert result.draft.model_dump() == original


def test_refusal_round_trip_has_no_sources_from_previous_turn():
    formatter = AnswerFormatter(QAConfig())
    result = make_result()
    assert formatter.format(result).citations
    refusal = replace(result, draft=AnswerDraft(confidence=0, insufficient_context=True))
    payload = formatter.format(refusal).model_dump(mode="json")
    assert payload["status"] == "insufficient_context"
    assert payload["citations"] == [] and payload["answer"] == ""
    assert QAAnswer.model_validate(payload).model_dump(mode="json") == payload


@pytest.mark.parametrize(
    "invalid",
    [
        {"prompt": "raw prompt"},
        {"context_hash": "digest"},
        {"status": "unknown"},
        {"confidence": 1.1},
        {"context_items": -1},
        {"retrieval_time_ms": -1.0},
        {"answer_time_ms": float("inf")},
    ],
)
def test_internal_contract_rejects_leaks_and_invalid_metadata(invalid):
    data = AnswerFormatter(QAConfig()).format(make_result()).model_dump()
    with pytest.raises(ValidationError):
        QAAnswer.model_validate({**data, **invalid})
