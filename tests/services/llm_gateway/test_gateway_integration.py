"""Gateway construction, legacy callers and shared daily budget enforcement."""

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from app.config.settings import Settings
from app.core.cost_tracker import CostTracker
from app.core.exceptions import BudgetExceededError
from app.integrations.llm.provider_chain import LLMProviderChain
from app.integrations.llm.usage import current_request_usage
from app.services.llm_gateway import LLMRequest, LLMRequestError, create_llm_gateway
from tests.fakes.llm import FakeLLMProvider


@pytest.fixture
def settings_env(monkeypatch):
    monkeypatch.setenv("COHERE_API_KEY", "")
    monkeypatch.setenv("QDRANT_URL", "")
    monkeypatch.setenv("QDRANT_API_KEY", "")
    monkeypatch.setenv("LLM_PRIMARY_PROVIDER", "ollama")
    monkeypatch.setenv("LLM_FALLBACK_PROVIDERS", "[]")
    monkeypatch.delenv("LLM_MAX_PROMPT_TOKENS", raising=False)


@pytest.mark.parametrize("value", ["0", "-1", "2.5", "invalid"])
def test_invalid_gateway_environment_is_rejected(settings_env, monkeypatch, value):
    monkeypatch.setenv("LLM_MAX_PROMPT_TOKENS", value)
    with pytest.raises(ValidationError, match="llm_max_prompt_tokens"):
        Settings(_env_file=None)


def test_helper_applies_environment_limit_only_to_gateway(settings_env, monkeypatch):
    assert Settings(_env_file=None).llm_max_prompt_tokens == 12_000
    monkeypatch.setenv("LLM_MAX_PROMPT_TOKENS", "1")
    provider = FakeLLMProvider(default_response="ok")
    chain = LLMProviderChain([provider])
    gateway = create_llm_gateway(Settings(_env_file=None), chain)
    with pytest.raises(LLMRequestError):
        gateway.chat(LLMRequest(prompt="too long"))
    assert not provider.calls
    assert chain.chat("too long") == "ok"
    assert gateway.chat(LLMRequest(prompt="fits")).text == "ok"
    assert provider.calls == [("chat", "too long"), ("chat", "fits")]


def test_daily_limit_denial_and_reset_share_one_tracker(settings_env, monkeypatch):
    tracker = CostTracker(daily_budget_usd=1.0, daily_request_limit=1)

    def record_attempt():
        usage = current_request_usage()
        assert usage is not None
        usage.record(9, 4, 0.25)
        tracker.track("groq", "test", 9, 4, 0.25)

    provider = FakeLLMProvider(
        default_response="ok", provider_name="groq", call_hook=record_attempt
    )
    chain = LLMProviderChain([provider], cost_tracker=tracker)
    gateway = create_llm_gateway(Settings(_env_file=None), chain)
    request = LLMRequest(prompt="question")
    first = gateway.chat(request)
    with pytest.raises(BudgetExceededError):
        gateway.chat(request)
    assert provider.calls == [("chat", "question")]
    assert current_request_usage() is None
    daily = {"requests_today": 1, "tokens_today": 13, "current_cost": 0.25}
    assert tracker.snapshot() == daily

    tomorrow = date.today() + timedelta(days=1)
    monkeypatch.setattr(
        "app.core.cost_tracker.date", type("NextDay", (), {"today": lambda: tomorrow})
    )
    second = gateway.chat(request)
    assert len(provider.calls) == 2
    assert second.request_id != first.request_id
    assert first.usage == second.usage
    assert not second.usage.estimated
    assert second.usage.cost_usd == 0.25
    assert tracker.snapshot() == daily
