"""UTC usage rollups and protected, model-free HTTP access."""

import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import WebServices, create_app
from app.api.v1.models import LLMUsageSummary
from app.services.repository.access_service import RepositoryAccessService
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore


@pytest.fixture
def store(tmp_path):
    database = SQLiteKnowledgeStore(tmp_path / "usage.db")
    try:
        yield database
    finally:
        database.close()


def test_usage_counts_distinct_requests_across_providers_and_exact_utc_window(store, monkeypatch):
    end = datetime(2026, 12, 17, 4, 0, 0, 123456, tzinfo=UTC)
    start = end - timedelta(days=1)

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return end

    monkeypatch.setattr("app.storage.knowledge.sqlite_store.datetime", Frozen)
    monkeypatch.setattr("app.services.repository.access_service.datetime", Frozen)
    local_start = start.astimezone(timezone(timedelta(hours=7)))
    rows = [
        ("old-1", None, "ollama", "success", None, start),
        ("old-2", None, "groq", "success", 0, end),
        ("failure", "request", "groq", "error", 1, local_start),
        ("fallback", "request", "ollama", "success", 0, end),
        ("before", None, "groq", "error", 1, start - timedelta(microseconds=1)),
        ("after", None, "ollama", "error", 1, end + timedelta(microseconds=1)),
        ("other", None, "unknown", "error", 1, end),
    ]
    conn = store.conn_manager.get_connection()
    with conn:
        conn.executemany(
            """INSERT INTO llm_logs
               (log_id,request_id,provider,model,status,tokens_estimated,created_at,
                tokens_in,tokens_out,cost_usd,prompt,response,error_message)
               VALUES (?,?,?,'test',?,?,?,10,5,0.125,'private','private','private')""",
            [(*row[:-1], row[-1].isoformat()) for row in rows],
        )
    access = RepositoryAccessService(store)
    bound = WebServices(Mock(), Mock(), llm_usage=access.get_llm_usage)
    with TestClient(create_app(bound), base_url="http://localhost") as client:
        assert client.get("/api/v1/llm/status").status_code == 503
        result = client.get("/api/v1/llm/usage")
        assert result.status_code == 200
        assert result.json() == {
            "period_days": 1,
            "requests": 3,
            "attempts": 4,
            "estimated_attempts": 1,
            "tokens_in": 40,
            "tokens_out": 20,
            "cost_usd": 0.5,
            "errors": 1,
            "by_provider": {"ollama": 2, "groq": 2},
        }
        assert LLMUsageSummary.model_validate_json(result.content).model_dump() == result.json()
        assert "private" not in result.text
        assert client.get("/api/v1/llm/usage?days=30").json()["attempts"] == 5


def test_no_usage_returns_zero_and_no_providers(store):
    assert RepositoryAccessService(store).get_llm_usage(30) == {
        "period_days": 30,
        "requests": 0,
        "attempts": 0,
        "estimated_attempts": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "cost_usd": 0.0,
        "errors": 0,
        "by_provider": {},
    }


@pytest.mark.parametrize("days", [0, 31, -1, 1.5, 1.0, True, "bad", ""])
def test_bad_days_are_rejected_before_storage(days):
    read = Mock()
    bound = WebServices(Mock(), Mock(), llm_usage=read)
    with TestClient(create_app(bound), base_url="http://localhost") as client:
        assert client.get("/api/v1/llm/usage", params={"days": days}).status_code == 422
    read.assert_not_called()
    with pytest.raises(ValueError):
        RepositoryAccessService(Mock()).get_llm_usage(days)


@pytest.mark.parametrize("path", ["status", "usage"])
def test_auth_origin_and_unavailable_readers(path):
    url = "/api/v1/llm/" + path
    auth = ("owner", "long-password-for-tests")
    config = WebConfig(_env_file=None, username=auth[0], password=auth[1])
    with TestClient(
        create_app(WebServices(Mock(), Mock()), config=config), base_url="http://localhost"
    ) as client:
        assert client.get(url).status_code == 401
        assert (
            client.get(url, auth=auth, headers={"Origin": "https://other.example"}).status_code
            == 403
        )
        assert client.get(url, auth=auth).status_code == 503


def test_storage_failure_is_sanitized():
    read = Mock(side_effect=sqlite3.OperationalError("private-db-path"))
    with TestClient(
        create_app(WebServices(Mock(), Mock(), llm_usage=read)), base_url="http://localhost"
    ) as client:
        result = client.get("/api/v1/llm/usage")
        assert result.status_code == 503
        assert "private-db-path" not in result.text
