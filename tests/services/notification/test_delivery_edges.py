import json
import sqlite3

import httpx
import pytest


@pytest.mark.parametrize(
    ("response", "state", "retry"),
    [
        (httpx.ConnectTimeout("private"), "failed", True),
        (httpx.ConnectError("private"), "failed", True),
        (httpx.WriteTimeout("private"), "unknown", False),
        (httpx.ReadTimeout("private"), "unknown", False),
        (httpx.Response(201, json={}), "unknown", False),
        (httpx.Response(201, json={"messageId": "\n"}), "unknown", False),
        (httpx.Response(202), "unknown", False),
        (httpx.Response(503), "unknown", False),
        (httpx.Response(400, json={"code": "duplicate_parameter"}), "unknown", False),
        (httpx.Response(403), "failed", False),
        (httpx.Response(429), "failed", True),
    ],
)
def test_one_post_per_grant(mail, response, state, retry):
    mail.handler.side_effect = [response, httpx.Response(201, json={"messageId": "ok"})]
    assert mail.legacy.deliver_all(mail.digest)[0].status == state
    mail.handler.assert_called_once()
    result = mail.service.send(mail.message)[0]
    assert result.status == ("accepted" if retry else state)
    assert mail.handler.call_count == 1 + retry
    keys = {
        json.loads(call.args[0].content)["headers"]["idempotencyKey"]
        for call in mail.handler.call_args_list
    }
    assert len(keys) == 1 + retry


def test_retry_after_persists(mail):
    mail.handler.side_effect = [httpx.Response(429, headers={"Retry-After": "3600"})]
    result = mail.service.send(mail.message)[0]
    assert result.status == "failed"
    assert mail.service.send(mail.message)[0].reused
    mail.handler.assert_called_once()


@pytest.mark.parametrize("method", ["claim", "finish"])
def test_storage_errors(mail, monkeypatch, method, caplog):
    def broken(*a, **kw):
        raise sqlite3.OperationalError(mail.address + " private")

    with monkeypatch.context() as patch:
        patch.setattr(mail.subscribers.store, method, broken)
        result = mail.service.send(mail.message)[0]
    if method == "claim":
        assert result.error_code == "storage_busy" and not result.delivery_id
        mail.handler.assert_not_called()
    else:
        assert result.status == "unknown"
        assert mail.service.send(mail.message)[0].status == "sending"
        mail.handler.assert_called_once()
    assert "private" not in caplog.text and mail.address not in caplog.text


def test_debug_log_privacy(mail, caplog):
    caplog.set_level("DEBUG")
    link = mail.subscribers.unsubscribe_link(mail.address, mail.base)
    mail.handler.side_effect = RuntimeError(link + mail.address + mail.message.markdown)
    result = mail.service.send(mail.message)[0]
    assert result.status == "unknown"
    for data in (
        link,
        link.split("=")[1],
        mail.address,
        mail.message.markdown,
        mail.message.html,
        "private",
    ):
        assert data not in caplog.text + repr(result)
