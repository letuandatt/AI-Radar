from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import WebServices, create_app
from tests.fakes.zalo import NOW, signed, webhook

PATH = "/api/webhook/zalo"


def app(handler=None):
    config = WebConfig(_env_file=None, username="operator", password="long-secret-for-tests")
    return create_app(WebServices(Mock(), Mock(), zalo=handler), config=config)


def send(client, **values):
    body, signature = signed(**values)
    return client.post(
        PATH,
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-ZEvent-Signature": signature[0],
            "Origin": "https://other.example.org",
            "X-Owner-ID": "03",
        },
    )


@pytest.mark.parametrize(
    ("event", "status"),
    [
        ({"app_id": "2"}, 403),
        ({"recipient": {"id": "04"}}, 403),
        ({"sender": {"id": "04"}}, 403),
        ({"message": {"text": "x"}}, 400),
        ({"text": " "}, 400),
        ({"text": "x" * 1001}, 400),
        ({"timestamp": str(NOW - 300001)}, 401),
        ({"event_name": "follow"}, 200),
    ],
)
def test_no_qa_for_invalid_or_ignored(tmp_path, event, status):
    handler, post = webhook(tmp_path / "db")
    with TestClient(app(handler), base_url="http://localhost") as client:
        result = send(client, **event)
        assert result.status_code == status
        assert result.json() == {"ok": status == 200, "duplicate": False}
        assert result.headers["cache-control"] == "no-store"
        handler.chat.ask.assert_not_called()
        post.assert_not_called()
        assert not handler.deliveries.list()


def test_only_signed_callback_exempt(tmp_path):
    handler, post = webhook(tmp_path / "db")
    with TestClient(app(handler), base_url="http://localhost") as client:
        assert client.get(PATH).status_code == 401
        assert client.post(PATH + "/").status_code == 401
        assert client.get("/api/v1/notifications").status_code == 401
        assert client.post(PATH, json={}).status_code == 401
        assert client.post(PATH, content=b"x").status_code == 415
        assert send(client).json() == {"ok": True, "duplicate": False}
        assert send(client).json() == {"ok": True, "duplicate": True}
        handler.queue.join()
        post.assert_called_once()
