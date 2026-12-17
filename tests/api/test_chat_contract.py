"""RAG-002 wire format for JSON and the final SSE payload, independent of HTTP."""

import json

import pytest
from pydantic import ValidationError

from app.services.qa.models import ChatCitation, ChatResponse

SOURCE = {
    "knowledge_id": "news-42",
    "title": "Tìm kiếm ngoại tuyến",
    "url": "https://example.org/news?lang=vi&id=42",
    "relevance_score": 0.84,
    "label": "K1",
}


def test_chat_response_serializes_only_the_public_contract():
    response = ChatResponse(
        conversation_id="turn-7",
        answer="Tìm kiếm hiện đã hoạt động ngoại tuyến [K1].",
        citations=[ChatCitation(**SOURCE)],
        grounded=True,
        confidence=0.91,
    )
    payload = {
        "conversation_id": "turn-7",
        "answer": "Tìm kiếm hiện đã hoạt động ngoại tuyến [K1].",
        "citations": [SOURCE],
        "grounded": True,
        "confidence": 0.91,
    }
    assert response.model_dump(mode="json") == json.loads(response.model_dump_json()) == payload
    assert ChatResponse.model_validate(payload) == response
    assert ChatResponse.model_validate_json(response.model_dump_json()) == response


def test_chat_refusal_uses_an_empty_citation_list():
    response = ChatResponse(conversation_id="turn-8", answer="", grounded=False, confidence=0)
    assert response.model_dump(mode="json") == {
        "conversation_id": "turn-8",
        "answer": "",
        "citations": [],
        "grounded": False,
        "confidence": 0.0,
    }


def test_schema_keeps_optional_label_and_required_public_fields():
    schema = ChatResponse.model_json_schema(mode="serialization")
    assert set(schema["required"]) == {"conversation_id", "answer", "grounded", "confidence"}
    assert schema["additionalProperties"] is False
    citation = schema["$defs"]["ChatCitation"]
    assert set(citation["required"]) == {"knowledge_id", "title", "url", "relevance_score"}
    assert citation["additionalProperties"] is False
    unlabeled = {key: value for key, value in SOURCE.items() if key != "label"}
    assert ChatCitation.model_validate(unlabeled).label is None


@pytest.mark.parametrize(
    "url",
    [
        "",
        "/relative",
        "https:///missing",
        "javascript:alert(1)",
        "https://user:password@example.org",
        "https://example.org:99999",
        "https://example.org/\npath",
        "https://example.org\\other",
    ],
)
def test_chat_citation_requires_absolute_http_links_without_credentials(url):
    with pytest.raises(ValidationError):
        ChatCitation.model_validate({**SOURCE, "url": url})


@pytest.mark.parametrize("field", ["prompt", "context_hash", "question", "retrieval_time_ms"])
def test_internal_qa_fields_cannot_escape_in_a_chat_response(field):
    response = {"conversation_id": "turn-7", "answer": "", "grounded": False, "confidence": 0}
    with pytest.raises(ValidationError):
        ChatResponse.model_validate({**response, field: "private"})


@pytest.mark.parametrize("score", [-0.01, 1.01, float("nan")])
def test_scores_are_bounded_in_citations_and_responses(score):
    with pytest.raises(ValidationError):
        ChatCitation.model_validate({**SOURCE, "relevance_score": score})
    with pytest.raises(ValidationError):
        ChatResponse(conversation_id="turn-7", answer="", grounded=False, confidence=score)
