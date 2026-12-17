"""End-to-end usage attribution and privacy with local SDK doubles."""

import asyncio
import logging
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr

from app.api.config import WebConfig
from app.config.settings import Settings
from app.core import application
from app.core.exceptions import PermanentLLMError, TransientLLMError
from app.integrations.llm.usage import current_request_usage, request_scope
from app.services.llm_gateway import LLMRequest, LLMResponse, create_llm_gateway
from app.services.qa import AnswerDraft, QueryAnalysisOutput
from app.services.repository.bootstrap import (
    create_chat_service,
    create_llm_chain,
    create_qa_service,
)
from app.services.retrieval.retrieval_models import RetrievalResponse, RetrievalResult
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore
from tests.api.test_routes import bound as bound

MARKER = "private-canary-241"


class Answer(BaseModel):
    answer: str


def _config(primary="ollama"):
    return Settings.model_construct(
        llm_primary_provider=primary,
        llm_rate_limit_rpm=0,
        groq_api_key=SecretStr(MARKER + "-key"),
    )


def _message(content, incoming=11, outgoing=5):
    return SimpleNamespace(
        content=content, usage_metadata={"input_tokens": incoming, "output_tokens": outgoing}
    )


def _result(parsed):
    return {"parsed": parsed, "parsing_error": None, "raw": _message(MARKER + "-raw")}


@pytest.fixture
def repository(tmp_path):
    path = tmp_path / "usage.sqlite"
    store = SQLiteKnowledgeStore(path)
    try:
        yield SimpleNamespace(sqlite_store=store, config=SimpleNamespace(sqlite_path=path))
    finally:
        store.close()


def _private_rows(repository, caplog):
    conn = repository.sqlite_store.conn_manager.get_connection()
    columns = [row[1] for row in conn.execute("PRAGMA table_info(llm_logs)")]
    rows = [dict(zip(columns, row, strict=True)) for row in conn.execute("SELECT * FROM llm_logs")]
    assert MARKER not in repr(rows) + caplog.text
    for row in rows:
        assert all(
            row[k] is None
            for k in ("prompt", "response", "error_message", "prompt_name", "prompt_version")
        )
    return rows


@pytest.mark.parametrize("name", ["ollama", "groq"])
def test_adapter_schema_and_sdk_failures_never_store_raw_data(repository, caplog, name):
    caplog.set_level(logging.DEBUG)
    settings = _config(name)
    with patch(f"app.integrations.llm.{name}_provider.create_{name}_chat_model") as sdk:
        chain = create_llm_chain(settings, initializer=repository)
        gateway = create_llm_gateway(settings, chain)
        request = LLMRequest(
            prompt=MARKER + "-query",
            metadata={"tag": MARKER},
            idempotency_key=MARKER + "-key",
        )

        def transport(prompt):
            for channel in ("httpx", "httpcore.http11", "groq._base_client", "ollama._client"):
                logging.getLogger(channel).debug("SDK payload %s", prompt)
            return _message(MARKER + "-response")

        sdk.return_value.invoke.side_effect = transport
        response = gateway.chat(request)
        assert response.text == MARKER + "-response"
        assert LLMResponse.model_validate_json(response.model_dump_json()) == response
        sdk.return_value.invoke.side_effect = PermissionError(MARKER + "-sdk")
        with pytest.raises(PermanentLLMError) as failure:
            gateway.chat(request)
        assert MARKER not in str(failure.value)
        structured = sdk.return_value.with_structured_output.return_value.invoke
        structured.return_value = {
            "raw": _message(MARKER + "-raw"),
            "parsed": None,
            "parsing_error": ValueError(MARKER + "-schema"),
        }
        with pytest.raises(ValueError):
            gateway.structured_chat(
                LLMRequest(prompt=MARKER, request_type="structured_chat", schema_name="Answer"),
                Answer,
            )
        assert sdk.return_value.invoke.call_count == 2
        structured.assert_called_once_with(MARKER)
    rows = _private_rows(repository, caplog)
    assert len(rows) == len({row["request_id"] for row in rows}) == 3
    assert [row["error_type"] for row in rows] == [None, "PermanentLLMError", "ValueError"]
    assert rows[1]["tokens_out"] == 0
    assert rows[2]["tokens_out"] == 5


@pytest.mark.parametrize("failure", ["sqlite_busy", "callback"])
def test_sink_failure_does_not_retry_or_reverse_result(repository, caplog, failure):
    settings = _config()
    with patch("app.integrations.llm.ollama_provider.create_ollama_chat_model") as sdk:
        chain = create_llm_chain(settings, initializer=repository)
        gateway = create_llm_gateway(settings, chain)
        sdk.return_value.invoke.return_value = _message("done")
        conn = repository.sqlite_store.conn_manager.get_connection()
        if failure == "sqlite_busy":
            conn.execute("BEGIN IMMEDIATE")
        else:
            chain.usage_logger.log = Mock(side_effect=TransientLLMError(MARKER))
        try:
            result = gateway.chat(LLMRequest(prompt="query"))
        finally:
            conn.rollback()
        sdk.return_value.invoke.assert_called_once_with("query")
        assert result.text == "done" and result.usage.estimated
        assert result.usage.tokens_in == 11
        assert chain.cost_tracker.requests_today == 1
        assert "unavailable" in caplog.text
        assert not _private_rows(repository, caplog)


@pytest.mark.asyncio
async def test_concurrent_legacy_threads_preserve_ids_and_counts(repository):
    barrier = Barrier(2, timeout=5)

    def invoke(prompt):
        barrier.wait()
        return _message("done", incoming=int(prompt))

    with patch("app.integrations.llm.ollama_provider.create_ollama_chat_model") as sdk:
        sdk.return_value.invoke.side_effect = invoke
        chain = create_llm_chain(_config(), initializer=repository)

        async def caller(prompt):
            with request_scope() as usage:
                await asyncio.to_thread(chain.chat, prompt)
                assert current_request_usage() is usage
                return usage.request_id, usage.tokens_in

        results = await asyncio.gather(caller("12"), caller("99"))
    assert current_request_usage() is None
    conn = repository.sqlite_store.conn_manager.get_connection()
    assert dict(conn.execute("SELECT request_id, tokens_in FROM llm_logs")) == dict(results)
    assert len(dict(results)) == 2
    assert [tokens for _, tokens in results] == [12, 99]


def test_web_chat_and_manual_view_share_logger_but_keep_separate_requests(
    bound, tmp_path, monkeypatch, caplog
):
    settings = _config()
    repository = SimpleNamespace(
        sqlite_store=bound.browse.access._store,
        config=SimpleNamespace(sqlite_path=tmp_path / "private.db"),
    )
    registry = Mock()
    monkeypatch.setattr(application, "_registry", registry)
    monkeypatch.setattr(application, "get_settings", lambda: settings)
    caplog.set_level(logging.DEBUG)
    bound.retrieval.get_related_items.return_value = RetrievalResponse(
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
    config = WebConfig(_env_file=None, enabled=True)
    with (
        patch("app.api.config.WebConfig", return_value=config),
        patch("app.api.bootstrap.WebServer") as server,
        patch("app.integrations.llm.ollama_provider.create_ollama_chat_model") as local,
        patch("app.integrations.llm.groq_provider.create_groq_chat_model") as remote,
    ):
        chain = create_llm_chain(settings, initializer=repository)
        qa = create_qa_service(repository, bound.retrieval, chain, settings)
        chat = create_chat_service(repository, qa, settings)
        components = dict(
            repository=repository,
            app_service=bound.app_service,
            retrieval=bound.retrieval,
            qa=qa,
            chat=chat,
            llm_chain=chain,
        )
        registry.get_component.side_effect = components.__getitem__
        application._init_web()
        app = server.call_args.args[0]
        manual = app.state.services.manual_add._extractor._llm_provider
        assert manual.usage_logger is chain.usage_logger
        assert manual.cost_tracker is chain.cost_tracker
        assert manual._rate_limiter is chain._rate_limiter
        api_invoke = remote.return_value.with_structured_output.return_value.invoke
        api_invoke.return_value = _result(Answer(answer=MARKER + "-manual"))
        manual.structured_chat(MARKER + "-article", Answer)
        invoke = local.return_value.with_structured_output.return_value.invoke
        invoke.side_effect = [
            _result(QueryAnalysisOutput(normalized_query="selected article", confidence=0.9)),
            _result(
                AnswerDraft(
                    answer="The selected article contains Text 0 [K1].",
                    confidence=0.9,
                    citation_ids=["K1"],
                )
            ),
        ]
        with TestClient(app, base_url="http://localhost") as client:
            answer = client.post(
                "/api/v1/chat/query",
                json={"query": MARKER + " question", "context_knowledge_id": "0"},
            )
            assert answer.status_code == 200 and answer.json()["grounded"]
            status = client.get("/api/v1/llm/status")
            summary = client.get("/api/v1/llm/usage")
            assert MARKER not in status.text + summary.text
            assert status.json()["primary_provider"] == "ollama"
            assert status.json()["budget"]["requests_today"] == 3
            assert summary.json()["by_provider"] == {"ollama": 2, "groq": 1}
            assert summary.json()["requests"] == summary.json()["attempts"] == 3
            assert summary.json()["cost_usd"] == chain.cost_tracker.current_cost
        api_invoke.assert_called_once()
        assert invoke.call_count == 2
    rows = _private_rows(repository, caplog)
    assert len({row["request_id"] for row in rows}) == 3
    assert all(row["attempt_no"] == 1 for row in rows)


def test_classified_retry_does_not_leak_exception_arguments(repository, caplog, monkeypatch):
    monkeypatch.setattr("app.core.retry.time.sleep", lambda _: None)
    with patch("app.integrations.llm.groq_provider.create_groq_chat_model") as sdk:
        sdk.return_value.invoke.side_effect = [TransientLLMError(MARKER), _message("ok")]
        chain = create_llm_chain(_config("groq"), initializer=repository)
        assert chain.chat(MARKER) == "ok"
        assert sdk.return_value.invoke.call_count == 2
    rows = _private_rows(repository, caplog)
    assert len({row["log_id"] for row in rows}) == 2
    assert len({row["request_id"] for row in rows}) == 1
    assert [row["attempt_no"] for row in rows] == [1, 2]
