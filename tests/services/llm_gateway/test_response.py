"""Meter the adapters through the real chain and gateway with SDK calls replaced."""

import sqlite3
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import SecretStr

from app.integrations.llm.factory import LLMProviderFactory
from app.integrations.llm.usage import current_request_usage
from app.services.llm_gateway import LLMGateway, LLMGatewayConfig, LLMRequest


@pytest.mark.parametrize("primary", ["ollama", "groq"])
@pytest.mark.parametrize(
    "metadata,expected",
    [
        ({"input_tokens": 19, "output_tokens": 7}, (19, 7, False)),
        ({"output_tokens": 7}, (10, 7, True)),
        ({"input_tokens": 19}, (19, 5, True)),
        (None, (10, 5, True)),
    ],
)
def test_usage_estimates_only_missing_parts(primary, metadata, expected, tmp_path):
    db = tmp_path / "repository.db"
    with patch(f"app.integrations.llm.{primary}_provider.create_{primary}_chat_model") as sdk:
        sdk.return_value.invoke.return_value = SimpleNamespace(
            content="x" * 20, usage_metadata=metadata
        )
        chain = LLMProviderFactory.create(
            primary_provider=primary, db_path=db, groq_api_key=SecretStr("fake-key")
        )
        response = LLMGateway(chain, LLMGatewayConfig()).chat(LLMRequest(prompt="y" * 40))
    usage = response.usage
    assert (usage.tokens_in, usage.tokens_out, usage.estimated) == expected
    assert chain.cost_tracker.requests_today == 1
    assert chain.cost_tracker.current_cost == usage.cost_usd
    assert (usage.cost_usd > 0) == (primary == "groq")
    sdk.return_value.invoke.assert_called_once()
    with sqlite3.connect(db) as conn:
        row = conn.execute(
            "SELECT request_id, attempt_no, provider, tokens_in, tokens_out, tokens_estimated "
            "FROM llm_logs"
        ).fetchone()
    assert row == (response.request_id, 1, primary, *expected)


def test_retry_and_fallback_use_one_id_and_do_not_bill_unanswered_attempts(tmp_path, monkeypatch):
    db = tmp_path / "usage.db"
    monkeypatch.setattr("app.core.retry.time.sleep", lambda _: None)
    with (
        patch("app.integrations.llm.groq_provider.create_groq_chat_model") as remote,
        patch("app.integrations.llm.ollama_provider.create_ollama_chat_model") as local,
    ):
        remote.return_value.invoke.side_effect = TimeoutError("timeout")
        local.return_value.invoke.return_value = SimpleNamespace(
            content="ok", usage_metadata={"input_tokens": 7, "output_tokens": 3}
        )
        chain = LLMProviderFactory.create(
            primary_provider="groq",
            fallback_providers=["ollama"],
            groq_api_key=SecretStr("key"),
            db_path=db,
        )
        result = LLMGateway(chain, LLMGatewayConfig()).chat(LLMRequest(prompt="abcdefgh"))
    assert remote.return_value.invoke.call_count == 3
    local.return_value.invoke.assert_called_once()
    assert result.usage.tokens_in == 3 * 2 + 7
    assert result.usage.tokens_out == 3
    assert result.usage.estimated
    assert chain.cost_tracker.requests_today == 1
    assert current_request_usage() is None
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT request_id, attempt_no, provider, status, tokens_out, cost_usd "
            "FROM llm_logs ORDER BY attempt_no"
        ).fetchall()
    assert rows == [(result.request_id, i, "groq", "error", 0, None) for i in (1, 2, 3)] + [
        (result.request_id, 4, "ollama", "success", 3, 0)
    ]
