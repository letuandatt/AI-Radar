"""Coexistence with email routes and the exported client contract."""

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import create_app
from app.services.email.subscriber_service import SubscriberService
from app.storage.knowledge.email_store import EmailStore
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore


def test_email_callback_uses_its_own_authentication(tmp_path):
    path = tmp_path / "email.db"
    SQLiteKnowledgeStore(path).close()
    service = SubscriberService(EmailStore(path), soft_bounce_limit=3)
    config = WebConfig(_env_file=None, username="owner", password="long-password-for-tests")
    app = create_app(config=config, subscribers=service, webhook_secret="x" * 32)
    with TestClient(app, base_url="http://localhost") as api:
        assert api.get("/api/v1/health").status_code == 401
        response = api.post(
            "/api/webhook/brevo",
            headers={"X-Brevo-Secret": "x" * 32},
            json={"event": "delivered", "email": "reader@example.org", "message-id": "1"},
        )
        assert response.status_code == 200
        assert api.post("/api/webhook/brevo", json={}).status_code == 401
        assert api.get("/api/email/unsubscribe?token=" + "x" * 32).status_code == 200


def test_committed_schema_matches_app():
    expected = create_app(config=WebConfig(_env_file=None)).openapi()
    actual = json.loads((Path(__file__).resolve().parents[2] / "web/openapi.json").read_text())
    assert actual == expected


def test_chat_schema_exposes_json_and_event_stream_without_runtime_dependencies():
    schema = create_app(config=WebConfig(_env_file=None)).openapi()
    assert schema["info"]["version"] == "0.8.0"
    post = schema["paths"]["/api/v1/chat/query"]["post"]
    assert post["operationId"] == "chatQuery"
    body = post["requestBody"]["content"]["application/json"]
    assert body["schema"]["$ref"] == "#/components/schemas/ChatQueryRequest"
    success = post["responses"]["200"]["content"]
    assert success["application/json"]["schema"]["$ref"] == "#/components/schemas/ChatResponse"
    assert "text/event-stream" in success
    assert {"400", "404", "415", "422", "503"} <= post["responses"].keys()


def test_llm_routes_export_only_read_operations_and_public_fields():
    schema = create_app(config=WebConfig(_env_file=None)).openapi()
    for path, operation, model in (
        ("status", "getLlmStatus", "LLMStatus"),
        ("usage", "getLlmUsage", "LLMUsageSummary"),
    ):
        operations = schema["paths"][f"/api/v1/llm/{path}"]
        assert set(operations) == {"get"}
        route = operations["get"]
        assert route["operationId"] == operation
        success = route["responses"]["200"]["content"]["application/json"]["schema"]
        assert success["$ref"] == f"#/components/schemas/{model}"
        assert {"401", "403", "422", "503"} <= route["responses"].keys()
        fields = schema["components"]["schemas"][model]["properties"]
        assert not {"prompt", "response", "text", "error_message", "api_key"} & fields.keys()
    param = schema["paths"]["/api/v1/llm/usage"]["get"]["parameters"][0]
    assert param["name"] == "days"
    assert param["schema"]["default"] == param["schema"]["minimum"] == 1
    assert param["schema"]["maximum"] == 30
