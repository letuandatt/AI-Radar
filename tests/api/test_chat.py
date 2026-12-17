"""HTTP chat delivery, including errors on both sides of the SSE header boundary."""

import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest

from app.config.qa import QAConfig
from app.services.qa import (
    AnswerDraft,
    AnswerFormatter,
    AnswerValidationError,
    ChatService,
    ContextValidationError,
    QANotFoundError,
    QARequestError,
    QAService,
    QAUnavailableError,
    QueryAnalysisOutput,
)
from app.services.repository.bootstrap import create_chat_service, create_qa_service
from app.services.retrieval.retrieval_models import (
    RetrievalResponse,
    RetrievalResult,
    RetrievalServiceUnavailableError,
)
from tests.api.test_routes import bound as bound
from tests.api.test_routes import client
from tests.fakes.llm import make_qa_provider
from tests.services.qa.test_formatter import make_result

PATH = "/api/v1/chat/query"
STREAM = {"Accept": "text/event-stream"}
BODY = {"query": "What changed?", "conversation_id": "thread-1", "context_knowledge_id": "0"}


@pytest.fixture
def runtime(bound):
    qa = Mock(spec=QAService)
    qa.ask.return_value = AnswerFormatter(QAConfig()).format(make_result())
    chat = ChatService(qa, bound.browse.access, QAConfig())
    return client(replace(bound, qa=qa, chat=chat)), qa


def frames(response):
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/event-stream; charset=utf-8"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-accel-buffering"] == "no"
    assert response.text.endswith("\n\n")
    for frame in response.text[:-2].split("\n\n"):
        name, data = frame.split("\n")
        assert name.startswith("event: ") and data.startswith("data: ")
        yield name[7:], json.loads(data[6:])


@pytest.mark.parametrize("accept", ["*/*", "application/json", "text/event-stream;q=0"])
def test_json_default_and_echo(runtime, accept):
    api, qa = runtime
    response = api.post(PATH, json=BODY, headers={"Accept": accept})
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json()["conversation_id"] == "thread-1"
    assert response.json()["grounded"]
    assert response.json()["citations"][0]["url"] == qa.ask.return_value.citations[0].source_url
    qa.ask.assert_called_once_with(BODY["query"], context_knowledge_id="0")


def test_sse_preserves_unicode_newlines_and_the_exact_json_result(runtime):
    api, qa = runtime
    qa.ask.return_value.answer = "Tiếng Việt\n\nevent: error\n\ndata: giả  [K1] ✅"
    expected = api.post(PATH, json=BODY).json()
    qa.ask.reset_mock()
    response = api.post(PATH, json=BODY, headers={"Accept": "TEXT/EVENT-STREAM; charset=utf-8"})
    meta, *tokens, done = frames(response)
    assert meta == ("meta", {"conversation_id": "thread-1", "phase": "retrieving"})
    assert tokens and all(event == "token" for event, _ in tokens)
    assert "".join(data["text"] for _, data in tokens) == expected["answer"]
    assert done == ("done", expected)
    qa.ask.assert_called_once_with(BODY["query"], context_knowledge_id="0")


@pytest.mark.parametrize("headers", [{}, STREAM])
def test_generated_id_and_valid_refusal(runtime, headers):
    api, qa = runtime
    qa.ask.return_value.status = "insufficient_context"
    qa.ask.return_value.answer = ""
    response = api.post(PATH, json={"query": "no evidence"}, headers=headers)
    assert response.status_code == 200
    if headers:
        meta, done = frames(response)
        assert done[0] == "done"
        data = done[1]
        assert meta[1]["conversation_id"] == data["conversation_id"]
    else:
        data = response.json()
    assert UUID(hex=data["conversation_id"]).version == 4
    assert not data["grounded"] and data["citations"] == []


@pytest.mark.parametrize("headers", [{}, STREAM])
@pytest.mark.parametrize(
    "changes, status",
    [
        ({"query": "  "}, 422),
        ({"query": "x" * 1001}, 422),
        ({"context_knowledge_id": "x" * 65}, 422),
        ({"unknown": "sensitive"}, 422),
        ({"conversation_id": "bad id"}, 400),
        ({"conversation_id": ""}, 400),
        ({"conversation_id": "x" * 65}, 422),
        ({"context_knowledge_id": "missing-sensitive"}, 404),
    ],
)
def test_preflight_errors_are_json_before_streaming(runtime, headers, changes, status):
    api, qa = runtime
    response = api.post(PATH, json={**BODY, **changes}, headers=headers)
    assert response.status_code == status
    assert response.headers["content-type"] == "application/json"
    assert "sensitive" not in response.text
    qa.ask.assert_not_called()


@pytest.mark.parametrize("media", ["text/plain", "application/problem+json", "application/xml", ""])
def test_json_required_before_body_parsing(runtime, media):
    api, qa = runtime
    response = api.post(PATH, content="not JSON", headers={"Content-Type": media})
    assert response.status_code == 415
    assert response.json() == {"detail": "JSON required"}
    qa.ask.assert_not_called()


def test_invalid_json_does_not_echo_body(runtime):
    api, qa = runtime
    response = api.post(PATH, content="sensitive", headers={"Content-Type": "application/json"})
    assert response.status_code == 422 and "sensitive" not in response.text
    qa.ask.assert_not_called()


@pytest.mark.parametrize("headers", [{}, STREAM])
def test_chat_is_unavailable_without_runtime_or_service(bound, headers):
    for api in (client(), client(bound)):
        assert api.post(PATH, json=BODY, headers=headers).status_code == 503


@pytest.mark.parametrize(
    "kind,status,code",
    [
        (QANotFoundError, 404, "not_found"),
        (QARequestError, 400, "invalid_request"),
        (QAUnavailableError, 503, "unavailable"),
        (ContextValidationError, 503, "unavailable"),
        (AnswerValidationError, 503, "unavailable"),
    ],
)
def test_generation_failures_are_safe_http_or_terminal_stream_errors(
    runtime, kind, status, code, caplog
):
    api, qa = runtime
    qa.ask.side_effect = kind("private provider details")
    response = api.post(PATH, json=BODY)
    assert response.status_code == status
    stream = api.post(PATH, json=BODY, headers=STREAM)
    meta, error = frames(stream)
    assert meta[0] == "meta" and error[0] == "error"
    assert error[1]["code"] == code
    assert "private provider details" not in response.text + stream.text + caplog.text


@pytest.mark.parametrize("headers", [{}, STREAM])
def test_blocking_work_runs_off_the_event_loop(runtime, headers):
    api, qa = runtime
    result = qa.ask.return_value

    def answer(*args, **kwargs):
        with pytest.raises(RuntimeError, match="no running event loop"):
            asyncio.get_running_loop()
        return result

    qa.ask.side_effect = answer
    response = api.post(PATH, json=BODY, headers=headers)
    assert response.status_code == 200
    if headers:
        assert list(frames(response))[-1][0] == "done"
    qa.ask.assert_called_once()


def test_auth_origin_and_size_boundaries(bound, runtime):
    api, qa = runtime
    private = client(bound, username="owner", password="long-password-for-tests")
    assert private.post(PATH, json=BODY).status_code == 401
    assert api.post(PATH, json=BODY, headers={"Origin": "https://evil.example"}).status_code == 403
    assert api.post(PATH, json={"query": "x" * 65537}).status_code == 413
    qa.ask.assert_not_called()


@pytest.mark.parametrize("related_available", [True, False])
def test_http_to_pinned_sqlite_evidence_through_both_service_factories(
    bound, tmp_path, related_available
):
    settings = SimpleNamespace(qa=QAConfig())
    initializer = SimpleNamespace(
        config=SimpleNamespace(sqlite_path=tmp_path / "private.db"),
        sqlite_store=bound.browse.access._store,
    )
    draft = AnswerDraft(
        answer="The selected article contains **Text 0** [k1]. See also Text 1 [K2].",
        confidence=0.93,
        citation_ids=["K1", "K2"],
    )
    provider = make_qa_provider("selected article", draft)
    hits = RetrievalResponse(
        query="selected article",
        results=[
            RetrievalResult(
                knowledge_id="1",
                title="Title 1",
                relevance_score=1.0,
                source_url="https://example.org",
                content_snippet="Text 1",
            )
        ],
    )
    if related_available:
        bound.retrieval.get_related_items.return_value = hits
    else:
        bound.retrieval.get_related_items.side_effect = RetrievalServiceUnavailableError("offline")
        bound.retrieval.search.return_value = hits
    qa = create_qa_service(initializer, bound.retrieval, provider, settings)
    chat = create_chat_service(initializer, qa, settings)
    assert provider.calls == []
    api = client(replace(bound, qa=qa, chat=chat))
    meta, *tokens, done = frames(api.post(PATH, json=BODY, headers=STREAM))
    assert provider.schemas == [QueryAnalysisOutput, AnswerDraft]
    assert meta[0] == "meta" and tokens and done[0] == "done"
    assert done[1]["grounded"] and "[K1]" in done[1]["answer"]
    source, second = done[1]["citations"]
    assert (second["knowledge_id"], second["label"], second["title"]) == ("1", "K2", "Title 1")
    assert (source["knowledge_id"], source["label"], source["title"]) == ("0", "K1", "Title 0")
    assert "prompt" not in done[1] and "context_hash" not in done[1]

    assert initializer.sqlite_store.delete_by_id("0")
    for headers in ({}, STREAM):
        response = api.post(PATH, json=BODY, headers=headers)
        assert response.status_code == 404
        assert response.headers["content-type"].startswith("application/json")
    assert provider.schemas == [QueryAnalysisOutput, AnswerDraft]
