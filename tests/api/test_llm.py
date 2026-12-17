"""Read current runtime policy without probing LLM providers."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import create_app
from app.config.settings import Settings
from app.core import application
from app.services.llm_gateway import LLMRequest
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore


def test_schema_only_routes_are_unavailable():
    with TestClient(create_app(), base_url="http://localhost") as client:
        for path in ("status", "usage"):
            assert client.get("/api/v1/llm/" + path).status_code == 503


def test_runtime_without_groq_has_live_status_and_usage(tmp_path, monkeypatch):
    db = tmp_path / "custom.sqlite"
    settings = Settings(
        _env_file=None,
        cohere_api_key="",
        qdrant_url="",
        qdrant_api_key="",
        llm_primary_provider="ollama",
        llm_fallback_providers=[],
        groq_api_key="",
        llm_max_prompt_tokens=100,
        llm_max_concurrent=3,
        llm_rate_limit_rpm=0,
    )
    repository = SimpleNamespace(
        config=SimpleNamespace(sqlite_path=db), sqlite_store=SQLiteKnowledgeStore(db)
    )
    components = {
        "repository": repository,
        "retrieval": None,
        "app_service": Mock(),
        "qa": None,
        "chat": None,
    }
    registry = Mock()
    registry.get_component.side_effect = components.__getitem__
    monkeypatch.setattr(application, "_registry", registry)
    monkeypatch.setattr(application, "get_settings", lambda: settings)
    config = WebConfig(_env_file=None, enabled=True)
    with (
        patch("app.api.config.WebConfig", return_value=config),
        patch("app.api.bootstrap.WebServer") as server,
        patch("app.integrations.llm.ollama_provider.create_ollama_chat_model") as local,
        patch("app.integrations.llm.groq_provider.create_groq_chat_model") as groq,
    ):
        local.return_value.invoke.return_value = SimpleNamespace(
            content="response", usage_metadata={"input_tokens": 12, "output_tokens": 4}
        )
        components["llm_chain"] = application._init_llm_chain()
        application._init_web()
        app = server.call_args.args[0]
        assert app.state.services.manual_add is None
        with TestClient(app, base_url="http://localhost") as client:
            first = client.get("/api/v1/llm/status")
            assert first.status_code == 200
            assert first.json() == {
                "primary_provider": "ollama",
                "fallback_providers": [],
                "models": {"ollama": settings.ollama_model},
                "budget": {"requests_today": 0, "tokens_today": 0, "current_cost": 0},
                "max_concurrent": 3,
                "max_prompt_tokens": 100,
                "rate_limit_rpm": 0,
            }
            local.return_value.invoke.assert_not_called()
            app.state.services.llm.chat(LLMRequest(prompt="question"))
            assert client.get("/api/v1/llm/status").json()["budget"]["tokens_today"] == 16
            assert client.get("/api/v1/llm/usage").json()["by_provider"] == {"ollama": 1}
            local.return_value.invoke.assert_called_once_with("question")
            groq.assert_not_called()
    repository.sqlite_store.close()
