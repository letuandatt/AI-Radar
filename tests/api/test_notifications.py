from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import WebServices, create_app
from app.services.notification.models import ChannelResult
from app.storage.knowledge.notification_store import NotificationStatusStore

URL = "/api/v1/notifications"


def test_filters_and_redaction(tmp_path):
    path = tmp_path / "db"
    path.touch()
    store = NotificationStatusStore(path)
    store.claim("alert:other", "log", "log", "alert")
    row = store.claim("system:internal", "zalo", "a" * 64, "system")
    store.finish(
        row.delivery_id,
        row.attempt_key,
        ChannelResult(status="accepted", provider_message_id="private"),
    )
    config = WebConfig(_env_file=None, username="owner", password="long-password-for-tests")
    services = WebServices(Mock(), Mock(), notifications=store)
    with TestClient(create_app(services, config=config), base_url="http://localhost") as api:
        assert api.get(URL).status_code == 401
        assert api.get(URL + "/" + row.delivery_id).status_code == 401
        api.auth = ("owner", "long-password-for-tests")
        assert api.get(URL, headers={"Origin": "https://other.example.org"}).status_code == 403
        assert len(api.get(URL).json()) == 2
        response = api.get(URL + "?channel=zalo&status=accepted&kind=system")
        assert response.status_code == 200
        (item,) = response.json()
        assert item["channel"] == "zalo"
        assert api.get(URL + "/" + row.delivery_id).json() == item
        for private in (row.attempt_key, "a" * 64, "private", "internal", "provider_message_id"):
            assert private not in response.text
        assert api.get(URL + "?channel=zalo&kind=alert").json() == []
        assert api.get(URL + "/missing").status_code == 404


@pytest.mark.parametrize(
    "bad",
    [
        "date=2026-02-30",
        "digest_date=20260102",
        "date=0",
        "kind=new",
        "status=lost",
        "channel=sms",
        "limit=0",
        "limit=201",
        "limit=1.0",
    ],
)
def test_validation(bad):
    with TestClient(create_app(), base_url="http://localhost") as api:
        assert api.get(URL + "?" + bad).status_code == 422


def test_schema_only_unavailable():
    with TestClient(create_app(), base_url="http://localhost") as api:
        assert api.get(URL).status_code == 503
        assert api.get(URL + "/any").status_code == 503
