import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.config import WebConfig
from app.api.factory import WebServices, create_app
from app.services.repository import bootstrap
from app.storage.knowledge.notification_store import NotificationStatusStore
from scripts.send_digest import main
from tests.services.intelligence.conftest import DAY

from .test_config import settings
from .test_wiring import email_env as email_env


@pytest.fixture
def runtime(mail, email_env, monkeypatch, tmp_path):
    monkeypatch.setenv("NOTIFICATION_ENABLED_CHANNELS", '["log","email"]')
    monkeypatch.setenv("NOTIFICATION_MAX_ATTEMPTS", "2")
    cfg = settings(
        sqlite_path=mail.path, digest_enabled=True, run_metrics_path=tmp_path / "runs.jsonl"
    )
    monkeypatch.setattr("app.config.settings.get_settings", lambda: cfg)
    factory = bootstrap.create_notification_service
    monkeypatch.setattr(
        bootstrap,
        "create_notification_service",
        lambda s: factory(s, transport=httpx.MockTransport(mail.handler)),
    )
    return cfg


def test_real_cli_and_history(runtime, mail):
    assert main(["--dry-run"]) == 0
    assert not runtime.run_metrics_path.exists()
    assert main(["--date", DAY]) == 0
    assert main(["--date", DAY]) == 0
    mail.handler.assert_called_once()
    metrics = [json.loads(s)["metrics"] for s in runtime.run_metrics_path.read_text().splitlines()]
    assert metrics[0]["accepted"] == 2 and metrics[1]["skipped"] == 2
    store = NotificationStatusStore(mail.path)
    bound = WebServices(Mock(), Mock(), notifications=store)
    with TestClient(
        create_app(bound, config=WebConfig(_env_file=None)), base_url="https://news.example.org"
    ) as api:
        url = "/api/v1/notifications"
        items = api.get(url, params={"digest_date": DAY}).json()
        assert len(items) == 2 and {r["channel"] for r in items} == {"email", "log"}
        for item in items:
            assert item["notification_id"] == mail.message.notification_id
            assert datetime.fromisoformat(item["created_at"]).utcoffset() == timedelta(0)
            assert item["attempts"] == 1 and item["status"] == "accepted"
            assert api.get(url + "/" + item["delivery_id"]).json() == item
        created = items[0]["created_at"][:10]
        response = api.get(url, params={"date": created, "digest_date": DAY, "channel": "email"})
        assert len(response.json()) == 1
        for secret in (
            mail.address,
            mail.message.markdown,
            "receipt",
            "attempt_key",
            "provider_message_id",
        ):
            assert secret not in response.text
    mail.generator.generate(DAY, rebuild=True)
    assert main(["--date", DAY]) == 1
    mail.handler.assert_called_once()


def test_restart_in_separate_interpreter(runtime, mail):
    from pathlib import Path

    assert main(["--date", DAY]) == 0
    code = """
import sys,httpx
from tests.services.notification.test_config import settings
from app.services.repository.bootstrap import create_notification_service
from app.services.notification.models import NotificationMessage
calls=[]
service=create_notification_service(settings(sqlite_path=sys.argv[1]),
    transport=httpx.MockTransport(lambda req:calls.append(req)))
results=service.send(NotificationMessage.model_validate_json(sys.stdin.read()))
assert len(results)==2 and all(r.reused and r.status=='accepted' for r in results)
assert not calls
"""
    subprocess.run(
        [sys.executable, "-c", code, str(mail.path)],
        input=mail.message.model_dump_json(),
        cwd=Path(__file__).resolve().parents[3],
        text=True,
        check=True,
        timeout=45,
    )
    mail.handler.assert_called_once()


def test_retry_budget_and_delivery_identity(runtime, mail):
    mail.handler.side_effect = lambda _: httpx.Response(429, headers={"Retry-After": "300"})
    store = NotificationStatusStore(mail.path)
    assert main(["--date", DAY]) == 1
    first = store.list(channel="email")[0]
    assert first.next_retry_at - first.updated_at >= timedelta(seconds=300)
    assert main(["--date", DAY]) == 1
    mail.handler.assert_called_once()
    with store.connection(write=True) as conn:
        conn.execute(
            "UPDATE notification_deliveries SET next_retry_at=? WHERE channel='email'",
            ((datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(),),
        )
    for _ in range(2):
        assert main(["--date", DAY]) == 1
    last = store.list(channel="email")[0]
    assert first.delivery_id == last.delivery_id and first.created_at == last.created_at
    assert last.attempts == 2 and not last.retryable and mail.handler.call_count == 2
    assert store.list(channel="log")[0].attempts == 1


def test_bounce_unsubscribe_and_missing_config(runtime, mail, monkeypatch):
    mail.subscribers.subscribe("unsubscribe@example.org")
    token = mail.subscribers.unsubscribe_link("unsubscribe@example.org", mail.base).split("=")[1]
    assert mail.subscribers.unsubscribe(token)
    mail.subscribers.handle_event(mail.address, "event", "hard_bounce")
    assert main(["--date", DAY]) == 0
    monkeypatch.delenv("EMAIL_BREVO_API_KEY")
    assert main(["--date", DAY]) == 1
    mail.handler.assert_not_called()
    assert not NotificationStatusStore(mail.path).list(channel="email")


def test_result_write_interrupted_after_post(runtime, mail, monkeypatch):
    import sqlite3

    from app.storage.knowledge.email_store import EmailStore

    original = EmailStore.finish

    def interrupted(store, key, status, message_id, **values):
        if status == "accepted":
            raise sqlite3.OperationalError("busy")
        return original(store, key, status, message_id, **values)

    monkeypatch.setattr(EmailStore, "finish", interrupted)
    assert main(["--date", DAY]) == 1
    assert main(["--date", DAY]) == 1
    mail.handler.assert_called_once()
    assert NotificationStatusStore(mail.path).list(channel="email")[0].status == "unknown"
    assert (
        mail.subscribers.store.delivery(mail.digest.digest_id, mail.address)["status"] == "unknown"
    )


def test_stable_event_identity():
    from app.services.notification.models import event_id

    first = event_id("system", "incident-1")
    assert first == event_id("system", "incident-1")
    assert first != event_id("system", "incident-2")
    assert first != event_id("alert", "incident-1")
    assert "incident" not in first


@pytest.mark.parametrize("day", ["0000-01-01", "2026-11-31", "20261201", "9999-01-01"])
def test_invalid_day_rejected_before_bootstrap(day):
    with pytest.raises(SystemExit) as error:
        main(["--date", day])
    assert error.value.code == 2
