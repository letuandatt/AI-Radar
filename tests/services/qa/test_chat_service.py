"""Stateless chat projection and streaming without a network or LLM."""

import logging
from unittest.mock import Mock
from uuid import UUID

import pytest

from app.config.qa import QAConfig
from app.services.qa import (
    AnswerFormatter,
    AnswerValidationError,
    ChatService,
    QANotFoundError,
    QARequestError,
    QAService,
    QAUnavailableError,
)
from app.services.repository.access_service import RepositoryAccessService
from tests.services.qa.test_formatter import make_result


def chat_fixture(**limits):
    qa, access = Mock(spec=QAService), Mock(spec=RepositoryAccessService)
    qa.ask.return_value = AnswerFormatter(QAConfig()).format(make_result())
    return ChatService(qa, access, QAConfig(**limits)), qa, access


def test_ask_projects_only_public_citation_fields_and_forwards_pin():
    chat, qa, _ = chat_fixture()
    response = chat.ask("What changed?", conversation_id="Reader_42-x", context_knowledge_id="id")
    qa.ask.assert_called_once_with("What changed?", context_knowledge_id="id")
    assert response.conversation_id == "Reader_42-x"
    assert response.answer == qa.ask.return_value.answer
    assert response.grounded and response.confidence == qa.ask.return_value.confidence
    assert response.citations[0].model_dump() == {
        "knowledge_id": "private-id-1",
        "title": "Release notes",
        "url": "https://example.org/news?part=1&sort=desc",
        "label": "K1",
        "relevance_score": 0.81234,
    }


@pytest.mark.parametrize("status", ["answered", "insufficient_context"])
def test_grounding_requires_both_evidence_and_an_answer(status):
    chat, qa, _ = chat_fixture()
    answer = qa.ask.return_value
    answer.status = status
    if status == "answered":
        answer.citations = []
    response = chat.ask("question")
    assert not response.grounded and response.citations == []


def test_conversation_ids_are_generated_per_request_or_echoed_exactly():
    chat, _, _ = chat_fixture()
    ids = {chat.ask("question").conversation_id for _ in range(2)}
    assert len(ids) == 2
    for cid in ids:
        assert UUID(hex=cid).version == 4 and UUID(hex=cid).hex == cid
    assert chat.ask("question", conversation_id="z" * 64).conversation_id == "z" * 64


@pytest.mark.parametrize("cid", ["", " ", "bad id", "x\n", "💬", "../x", "a" * 65])
def test_bad_conversation_ids_stop_before_qa(cid):
    chat, qa, _ = chat_fixture()
    with pytest.raises(QARequestError):
        chat.ask("question", conversation_id=cid)
    with pytest.raises(QARequestError):
        next(chat.stream("question", conversation_id=cid))
    qa.ask.assert_not_called()


@pytest.mark.parametrize("query", ["  ", "12345"])
def test_query_limits_are_enforced_before_generation(query):
    chat, qa, _ = chat_fixture(max_question_chars=4)
    with pytest.raises(QARequestError):
        chat.validate_request(query, None)
    qa.ask.assert_not_called()


def test_context_preflight_checks_only_supplied_ids():
    chat, qa, access = chat_fixture()
    chat.validate_context(None)
    access.get_knowledge_item.assert_not_called()
    chat.validate_context("exists")
    access.get_knowledge_item.assert_called_once_with("exists")
    access.get_knowledge_item.return_value = None
    with pytest.raises(QANotFoundError):
        chat.validate_context("gone")
    qa.ask.assert_not_called()


def test_stream_delivers_meta_before_work_then_exact_markdown_and_one_result():
    chat, qa, _ = chat_fixture()
    text = "  **Bản tin**  mới\n\n- Tin\tthứ nhất [K1]\n"
    qa.ask.return_value.answer = text
    events = chat.stream("query", context_knowledge_id="pinned")
    meta = next(events)
    qa.ask.assert_not_called()
    cid = meta.data["conversation_id"]
    assert meta.event == "meta" and meta.data["phase"] == "retrieving"
    assert UUID(hex=cid).version == 4
    *tokens, done = list(events)
    assert len(tokens) > 1 and all(t.event == "token" for t in tokens)
    assert "".join(t.data["text"] for t in tokens) == text
    assert done.event == "done" and done.data["answer"] == text
    assert done.data["conversation_id"] == cid and done.data["grounded"]
    assert done.data["citations"][0]["label"] == "K1"
    assert done.data["confidence"] == qa.ask.return_value.confidence
    qa.ask.assert_called_once_with("query", context_knowledge_id="pinned")


def test_empty_refusal_has_no_synthetic_token():
    chat, qa, _ = chat_fixture()
    qa.ask.return_value.status = "insufficient_context"
    qa.ask.return_value.answer = ""
    meta, done = chat.stream("query", conversation_id="abc")
    assert meta.event == "meta" and done.event == "done"
    assert done.data["conversation_id"] == "abc"
    assert not done.data["grounded"] and done.data["citations"] == []


@pytest.mark.parametrize(
    "kind,code",
    [
        (QANotFoundError, "not_found"),
        (QARequestError, "invalid_request"),
        (QAUnavailableError, "unavailable"),
        (AnswerValidationError, "unavailable"),
        (RuntimeError, "unavailable"),
    ],
)
def test_stream_failure_is_terminal_and_content_free(kind, code, caplog):
    chat, qa, _ = chat_fixture()
    qa.ask.side_effect = kind("private provider error")
    with caplog.at_level(logging.DEBUG):
        meta, error = chat.stream("private question")
    assert meta.event == "meta" and error.event == "error"
    assert error.data["code"] == code
    assert "private" not in str(error.data) + caplog.text
    qa.ask.assert_called_once()
