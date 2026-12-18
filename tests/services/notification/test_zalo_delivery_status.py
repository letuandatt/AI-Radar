import sqlite3
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from multiprocessing import get_context
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import WebServices, create_app

from .test_zalo_channel import alert, build, grant


def accepted():
    return httpx.Response(200, json={"error": 0, "data": {"message_id": "sensitive-receipt"}})


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (httpx.Response(401), "failed"),
        (httpx.ReadTimeout("lost"), "unknown"),
        (httpx.Response(500), "unknown"),
    ],
)
def test_no_auto_resubmit_after_restart(mail, reply, expected):
    handler = Mock(side_effect=[reply, accepted()])
    ids = set()
    for _ in range(2):
        service = build(mail.path, handler, source=grant)
        (result,) = service.send(mail.message)
        assert result.status == expected
        ids.add(result.delivery_id)
    assert len(ids) == 1
    handler.assert_called_once()


def test_deadline_and_expiration(mail):
    clock = [100]
    handler = Mock(side_effect=[httpx.Response(429, headers={"Retry-After": "300"}), accepted()])
    service = build(mail.path, handler, source=grant, now=lambda: clock[0])
    first = service.send(alert())[0]
    assert service.send(alert())[0].reused
    with service.store.connection(write=True) as conn:
        conn.execute(
            "UPDATE notification_deliveries SET next_retry_at=?",
            ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),),
        )
    clock[0] = 90 + 48 * 3600
    assert service.send(alert())[0].error_code == "policy_not_verified"
    assert service.store.get(first.delivery_id).attempts == 1
    handler.assert_called_once()


def test_retry_cap_and_stale_finish(mail):
    handler = Mock(side_effect=[httpx.ConnectTimeout("before"), httpx.Response(429)])
    service = build(mail.path, handler, source=grant)
    (result,) = service.send(alert())
    with service.store.connection() as conn:
        old = conn.execute("SELECT attempt_key FROM notification_deliveries").fetchone()[0]
    assert service.send(alert())[0].delivery_id == result.delivery_id
    assert service.send(alert())[0].reused
    assert handler.call_count == 2
    from app.services.notification.models import ChannelResult

    assert not service.store.finish(result.delivery_id, old, ChannelResult(status="accepted"))
    row = service.store.get(result.delivery_id)
    assert row.status == "failed" and row.attempts == 2 and not row.retryable


def test_busy(mail, monkeypatch):
    handler = Mock()
    service = build(mail.path, handler, source=grant)
    monkeypatch.setattr(service.store, "claim", Mock(side_effect=sqlite3.OperationalError()))
    assert service.send(alert())[0].error_code == "storage_busy"
    handler.assert_not_called()


def test_mixed_and_redacted_history(mail):
    uid = "0012345678901234"
    handler = Mock(side_effect=[accepted()])
    service = build(
        mail.path, handler, source=grant, channels=["log", "zalo"], zalo_recipient_id=uid
    )
    log, zalo = service.send(mail.message)
    assert zalo.status == log.status == "accepted"
    assert len(zalo.recipient) == 64 and zalo.recipient != uid
    with service.store.connection() as conn:
        assert uid not in "".join(conn.iterdump())
    app = create_app(
        WebServices(Mock(), Mock(), notifications=service.store), config=WebConfig(_env_file=None)
    )
    with TestClient(app, base_url="http://localhost") as client:
        url = "/api/v1/notifications"
        assert len(client.get(url).json()) == 2
        result = client.get(url + "?channel=zalo")
        (item,) = result.json()
        detail = client.get(url + "/" + zalo.delivery_id)
        assert detail.json() == item
        for private in (
            uid,
            zalo.recipient,
            "fake-token",
            "sensitive-receipt",
            mail.message.markdown,
        ):
            assert private not in result.text + detail.text


def race(path):
    handler = Mock(side_effect=httpx.ReadTimeout("lost"))
    service = build(path, handler, source=grant)
    result = service.send(alert())[0]
    return result.delivery_id, handler.call_count


def test_two_processes_then_restart(mail):
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context("spawn")) as pool:
        results = list(pool.map(race, [mail.path] * 2))
    assert len({r[0] for r in results}) == 1
    assert sum(r[1] for r in results) == 1
    assert race(mail.path)[1] == 0
