from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import WebServices, create_app
from app.api.v1.admin import IntegrationConfig
from app.services.repository.access_service import RepositoryAccessService
from app.services.repository.bootstrap import create_notification_service
from app.storage.knowledge.notification_store import NotificationStatusStore
from app.storage.knowledge.sqlite_store import SQLiteKnowledgeStore
from tests.fakes.zalo import configured

AUTH = ("operator", "private-test-password")
URL = "/api/v1/admin/integrations"
ORIGIN = {"Origin": "http://localhost:5173"}


@pytest.fixture
def bound(tmp_path):
    path = tmp_path / "store.db"
    cfg = configured(
        sqlite_path=path,
        notification={"enabled_channels": ["log", "zalo"]},
        mcp_enabled="false",
        llm_daily_budget_usd=4.25,
    )
    db = SQLiteKnowledgeStore(path)
    web = WebConfig(_env_file=None, username=AUTH[0], password=AUTH[1])
    services = WebServices(
        Mock(),
        Mock(),
        notifications=NotificationStatusStore(path, cfg.notification),
        llm_activity=RepositoryAccessService(db).get_llm_activity,
        integrations=IntegrationConfig.from_settings(cfg, web),
    )
    try:
        with TestClient(create_app(services, config=web), base_url="http://localhost") as client:
            yield client, cfg, db, services
    finally:
        db.close()


def test_operator_only_and_safe_projection(bound):
    client, cfg, db, services = bound
    for url in [URL, "/api/v1/admin/activity"]:
        assert client.get(url).status_code == 401
    assert client.put(URL + "/log", headers=ORIGIN, json={"paused": True}).status_code == 401
    client.auth = AUTH
    response = client.get(URL)
    assert "no-store" in response.headers["cache-control"]
    assert response.json() == dict(
        can_edit=True,
        daily_budget_usd=4.25,
        daily_request_limit=None,
        daily_token_limit=None,
        enabled_channels=["log", "zalo"],
        paused_channels=[],
        zalo_configured=True,
        zalo_webhook=False,
        manual_add=False,
        mcp_enabled=False,
        email_callbacks=False,
        email_configured=False,
        history_available=True,
        external_api=False,
    )
    for value in [cfg.zalo_access_token, cfg.zalo_webhook_secret, str(cfg.sqlite_path), AUTH[1]]:
        assert value not in response.text
    for origin in [{}, {"Origin": "https://other.example.org"}]:
        assert client.put(URL + "/log", headers=origin, json={"paused": True}).status_code == 403
    with TestClient(
        create_app(services, config=WebConfig(_env_file=None)), base_url="http://localhost"
    ) as local:
        assert not local.get(URL).json()["can_edit"]
        assert local.put(URL + "/log", headers=ORIGIN, json={"paused": True}).status_code == 403
    assert not services.notifications.paused_channels()


def test_pause_limits_future_jobs_only(bound):
    client, cfg, _, services = bound
    client.auth = AUTH

    def set_pause(name, **body):
        return client.put(URL + "/" + name, json=body, headers=ORIGIN)

    assert set_pause("email", paused=False).status_code == 409
    assert set_pause("unknown", paused=True).status_code == 422
    assert set_pause("log", paused="false").status_code == 422
    assert set_pause("log", paused=True, token="private").status_code == 422
    for _ in range(2):
        assert set_pause("zalo", paused=True).json()["paused_channels"] == ["zalo"]
    assert NotificationStatusStore(cfg.sqlite_path).paused_channels() == {"zalo"}
    assert list(create_notification_service(cfg).channels) == ["log"]
    assert cfg.notification.enabled_channels == ["log", "zalo"]
    assert set_pause("log", paused=True).status_code == 200
    assert not create_notification_service(cfg).channels
    assert set_pause("zalo", paused=False).json()["paused_channels"] == ["log"]
    assert list(create_notification_service(cfg).channels) == ["zalo"]
    assert services.notifications.list() == []


def test_activity_bounds_and_zero_fill(bound):
    client, cfg, store, _ = bound
    client.auth = AUTH
    end = datetime.now(UTC)
    rows = [
        ("ollama", "success", end - timedelta(minutes=15)),
        ("groq", "error", end - timedelta(hours=7)),
        ("ollama", "success", end - timedelta(days=5)),
        ("other", "error", end - timedelta(minutes=10)),
    ]
    conn = store.conn_manager.get_connection()
    with conn:
        conn.executemany(
            """INSERT INTO llm_logs (log_id,provider,model,status,created_at,
            tokens_in,tokens_out,cost_usd,prompt) VALUES (?,?,'private',?,?,10,5,0.25,'secret')""",
            [
                (str(i), provider, status, dt.astimezone(timezone(timedelta(hours=7))).isoformat())
                for i, (provider, status, dt) in enumerate(rows)
            ],
        )
    for days, size, total in [(1, 24, 2), (7, 7, 3), (30, 30, 3)]:
        result = client.get("/api/v1/admin/activity", params={"days": days})
        assert (
            result.status_code == 200
            and "secret" not in result.text
            and "private" not in result.text
        )
        data = result.json()
        assert len(data) == size and data[-1]["tokens"] == (15 if days == 1 else 30)
        assert sum(d["errors"] for d in data) == 1
        assert sum(d["attempts"] for d in data) == total
        assert sum(d["cost_usd"] for d in data) == total * 0.25
        assert data == sorted(data, key=lambda d: d["start"])
    for bad in ["0", "31", "1.0"]:
        assert client.get("/api/v1/admin/activity", params={"days": bad}).status_code == 422
