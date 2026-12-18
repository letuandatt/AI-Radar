from threading import Event

from fastapi.testclient import TestClient

from app.api.factory import create_app
from tests.api.test_zalo_webhook import PATH, app, send
from tests.fakes.zalo import signed, webhook


def test_disabled_no_schema_and_no_probe(tmp_path):
    handler, post = webhook(tmp_path / "db", zalo_webhook_enabled=False)
    for application in (create_app(), app(), app(handler)):
        assert PATH not in application.openapi()["paths"]
        with TestClient(application, base_url="http://localhost") as client:
            result = send(client)
            assert result.status_code == 503 and result.headers["cache-control"] == "no-store"
    post.assert_not_called()


def test_boundaries(tmp_path):
    handler, post = webhook(tmp_path / "db")
    body, sig = signed()
    headers = [("Content-Type", "application/json"), ("X-ZEvent-Signature", sig[0])]
    with TestClient(app(handler), base_url="http://localhost") as client:
        for content, extra, code in (
            (body, [headers[1]], 401),
            (body, [("host", "outside.example.org")], 400),
            (body + b" ", [], 401),
            (b"{bad", [], 400),
            (iter([b"x" * 32768, b"x" * 32769]), [], 413),
        ):
            response = client.post(PATH, content=content, headers=headers + extra)
            assert response.status_code == code
            assert response.headers["cache-control"] == "no-store"
        assert (
            client.get(
                "/api/v1/health", headers={"Origin": "https://outside.example.org"}
            ).status_code
            == 403
        )
    post.assert_not_called()


def test_ack_before_processing_and_duplicate_before_quota(tmp_path):
    handler, post = webhook(tmp_path / "db", zalo_global_per_minute=1)
    busy, release = Event(), Event()

    def blocked(text):
        busy.set()
        release.wait(timeout=5)
        return handler.chat.ask.return_value

    handler.chat.ask.side_effect = blocked
    with TestClient(app(handler), base_url="http://localhost") as client:
        try:
            assert send(client).status_code == 200
            assert busy.wait(timeout=2)
            assert send(client).json() == {"ok": True, "duplicate": True}
            limited = send(client, msg_id="unique")
            assert limited.status_code == 429
            assert limited.json() == {"ok": False, "duplicate": False}
            post.assert_not_called()
        finally:
            release.set()
        handler.queue.join()
        post.assert_called_once()


def test_bootstrap_with_shared_chat_and_persistent_store(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    import httpx

    from app.api import bootstrap
    from app.api.config import WebConfig
    from app.integrations.zalo.zalo_client import ZaloOAClient
    from app.services.qa import ChatResponse
    from tests.fakes.zalo import NOW, configured

    path = tmp_path / "shared.db"
    path.touch()
    initializer = SimpleNamespace(sqlite_store=Mock(), config=SimpleNamespace(sqlite_path=path))
    chat = Mock()
    chat.ask.return_value = ChatResponse(
        conversation_id="example", answer="", grounded=False, confidence=0
    )
    post = Mock(
        side_effect=lambda request: httpx.Response(
            200, json={"error": 0, "data": {"message_id": "ok"}}
        )
    )
    monkeypatch.setattr(
        bootstrap, "ZaloOAClient", lambda c: ZaloOAClient(c, transport=httpx.MockTransport(post))
    )
    monkeypatch.setattr(bootstrap.WebServer, "start", lambda self: self.server.config.app)
    app = bootstrap.start_web(
        initializer,
        Mock(),
        None,
        WebConfig(_env_file=None),
        chat=chat,
        settings=configured(sqlite_path=path),
    )
    handler = app.state.services.zalo
    handler.events.clock = lambda: NOW / 1000
    with TestClient(app, base_url="http://localhost") as api:
        assert send(api).status_code == 200
        handler.queue.join()
        chat.ask.assert_called_once_with("Xin chào 🌷")
        post.assert_called_once()
        (item,) = api.get("/api/v1/notifications?channel=zalo").json()
        assert item["kind"] == "system" and item["status"] == "accepted"
    assert not handler.events.owner.is_locked
