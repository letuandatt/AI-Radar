"""0.7.1 release smoke. External delivery and inference stay on deterministic doubles."""

from contextlib import closing
from functools import partial
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import WebServices, create_app
from app.config.settings import Settings
from app.core.exceptions import TransientLLMError
from app.integrations.external.errors import ExternalAPIError
from app.mcp.config import MCPConfig, RepositoryConfig
from app.mcp.readonly import open_readonly_repository
from app.mcp.server import authenticated_http, create_mcp_server
from app.services.external_api.models import ExternalAPIRequest
from app.services.llm_gateway import LLMRequest, create_llm_gateway, read_llm_status
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.bootstrap import create_llm_chain, create_manual_llm_chain
from app.storage.knowledge.notification_store import NotificationStatusStore
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore
from tests.api.test_zalo_webhook import send
from tests.fakes.zalo import webhook
from tests.integrations.external.conftest import Data
from tests.integrations.external.conftest import config as config
from tests.integrations.external.conftest import contracts as contracts
from tests.mcp.conftest import database as database
from tests.mcp.conftest import session_for
from tests.services.external_api.test_response import make_service
from tests.services.notification.conftest import (
    digest_env as digest_env,
)
from tests.services.notification.conftest import (
    environment as environment,
)
from tests.services.notification.conftest import (
    mail as mail,
)
from tests.services.notification.conftest import (
    prepared as prepared,
)


def test_release_web(mail, tmp_path):
    s = Settings(
        _env_file=None,
        groq_api_key="fake",
        cohere_api_key="",
        qdrant_url="",
        qdrant_api_key="",
        llm_primary_provider="ollama",
        llm_fallback_providers=[],
        llm_rate_limit_rpm=0,
    )
    handler, post = webhook(tmp_path / "oa.db")
    with (
        closing(SQLiteKnowledgeStore(mail.path)) as db,
        patch("app.integrations.llm.ollama_provider.create_ollama_chat_model") as local,
        patch("app.integrations.llm.factory.GroqProvider") as remote,
    ):
        local.return_value.invoke.return_value = SimpleNamespace(
            content="ok", usage_metadata={"input_tokens": 10, "output_tokens": 2}
        )
        chain = create_llm_chain(
            s, initializer=SimpleNamespace(config=SimpleNamespace(sqlite_path=mail.path))
        )
        gateway = create_llm_gateway(s, chain)
        remote.return_value.estimate_cost.return_value = 0.01
        remote.return_value.chat.side_effect = TransientLLMError("offline")
        with pytest.raises(TransientLLMError):
            create_manual_llm_chain(s, shared_chain=chain).chat("article")
        local.return_value.invoke.assert_not_called()
        assert mail.service.send(mail.message)[0].status == "accepted"
        mail.handler.assert_called_once()
        bound = WebServices(
            Mock(),
            Mock(),
            llm=gateway,
            llm_status=partial(read_llm_status, s, chain),
            llm_usage=RepositoryAccessService(db).get_llm_usage,
            notifications=NotificationStatusStore(mail.path),
            zalo=handler,
        )
        app = create_app(bound, config=WebConfig(_env_file=None))
        assert app.version == "0.7.1"
        assert not any(
            "webhook" in p or "mcp" in p or "external" in p for p in app.openapi()["paths"]
        )
        with TestClient(app, base_url="http://localhost") as api:
            gateway.chat(LLMRequest(prompt="question"))
            assert api.get("/api/v1/llm/status").json()["primary_provider"] == "ollama"
            assert api.get("/api/v1/llm/usage").json()["by_provider"]["ollama"] == 1
            url = "/api/v1/notifications"
            (row,) = api.get(url + "?channel=email&status=accepted&kind=digest").json()
            assert api.get(url + "/" + row["delivery_id"]).json() == row
            assert mail.address not in str(row)
            assert send(api).status_code == 200
            assert send(api).json()["duplicate"]
            handler.queue.join()
            post.assert_called_once()


def test_external(config):
    handler = Mock(return_value=httpx.Response(200, json={"value": "ok"}))
    service = make_service(config, handler)
    assert service.request_json(ExternalAPIRequest(operation="read"), Data).value == "ok"
    with pytest.raises(ExternalAPIError):
        service.request(ExternalAPIRequest(operation="unapproved"))
    handler.assert_called_once()


async def test_mcp_transports(database):
    async with session_for(database) as session:
        assert (await session.call_tool("list_recent_items", {})).structuredContent["items"] == []
    cfg = MCPConfig(enabled=True, transport="streamable-http", auth_token="example")
    with open_readonly_repository(cfg, RepositoryConfig(sqlite_path=database)) as deps:
        app = authenticated_http(create_mcp_server(*deps, cfg), cfg)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as api:
            assert (await api.post("http://127.0.0.1:8765/mcp")).status_code == 401
