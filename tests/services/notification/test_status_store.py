import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from app.services.notification.config import NotificationConfig
from app.services.notification.models import ChannelResult, Claim
from app.storage.knowledge.notification_store import NotificationStatusStore


@pytest.fixture
def store(tmp_path):
    db = tmp_path / "knowledge.db"
    db.touch()
    return NotificationStatusStore(
        db, NotificationConfig(max_attempts=2, retry_backoff_seconds=0, history_limit=1)
    )


def test_migration_concurrency_and_limits(store):
    def race(i):
        return NotificationStatusStore(store.path).claim("system:event", "log", str(i), "system")

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(race, range(6)))
    (first,) = [item for item in results if isinstance(item, Claim)]
    assert all(item.delivery_id == first.delivery_id for item in results)
    failure = ChannelResult(status="failed", retryable=True)
    assert store.finish(first.delivery_id, first.attempt_key, failure)
    second = store.claim("system:event", "log", "log", "system")
    assert second.delivery_id == first.delivery_id and second.attempts == 2
    assert not store.finish(first.delivery_id, first.attempt_key, ChannelResult(status="accepted"))
    assert store.finish(second.delivery_id, second.attempt_key, failure)
    assert not store.get(first.delivery_id).retryable
    assert store.claim("system:event", "log", "log", "system").reused
    store.claim("alert:x", "log", "log", "alert")
    assert len(store.list()) == 1 and len(store.list(limit=2)) == 2


def test_retry_after_backoff_and_utc(store):
    claim = store.claim("id", "log", "log", "alert")
    result = ChannelResult(status="failed", retryable=True, retry_after_seconds=180)
    assert store.finish(claim.delivery_id, claim.attempt_key, result)
    row = store.get(claim.delivery_id)
    assert row.updated_at.utcoffset() == timedelta(0)
    assert row.next_retry_at - row.updated_at == timedelta(seconds=180)
    assert store.claim("id", "log", "log", "alert").reused


@pytest.mark.parametrize("state", ["skipped", "not_configured"])
def test_no_submit_can_recheck(store, state):
    claim = store.claim("id", "log", "log", "alert")
    assert store.finish(claim.delivery_id, claim.attempt_key, ChannelResult(status=state))
    next_claim = store.claim("id", "log", "log", "alert")
    assert next_claim.attempts == 2


def test_guards(store):
    with pytest.raises(ValueError):
        store.claim("id", "email", "a@example.org", "alert")
    with pytest.raises(ValueError):
        store.claim("id", "zalo", "raw", "alert")
    assert not store.claim(
        "digest:fake", "log", "log", "digest", digest_date="2026-01-01"
    ).delivery_id
    assert not store.list()


def test_email_completion_rollback(mail):
    store = mail.subscribers.store
    key = store.claim(mail.digest.digest_id, mail.address)
    with store.connection() as conn:
        conn.execute("""CREATE TRIGGER fail_save BEFORE UPDATE ON email_deliveries
        BEGIN SELECT RAISE(ABORT,'simulated failure'); END""")
    with pytest.raises(sqlite3.Error):
        store.finish(key, "accepted", "receipt")
    with store.connection() as conn:
        for table in ("email_deliveries", "notification_deliveries"):
            assert conn.execute(f"SELECT status FROM {table}").fetchone()[0] == "sending"
