from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
import pytest

from app.services.digest.formatter import digest_message
from app.storage.knowledge.email_store import EmailStore
from tests.services.intelligence.conftest import DAY


def test_both_callers_race_across_connections(mail):
    barrier = Barrier(8)

    def deliver(n):
        barrier.wait(timeout=5)
        if n % 2:
            return mail.legacy.deliver_all(mail.digest)[0].status
        return mail.service.send(mail.message)[0].status

    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(deliver, range(8)))
    assert "accepted" in statuses and set(statuses) <= {"accepted", "sending"}
    mail.handler.assert_called_once()
    assert mail.legacy.deliver_all(mail.digest)[0].status == "accepted"
    assert mail.service.send(mail.message)[0].reused
    mail.handler.assert_called_once()


@pytest.mark.parametrize("state", ["accepted", "sending", "unknown", "failed"])
def test_legacy_state_before_migration(mail, state):
    with mail.subscribers.store.connection() as conn:
        conn.execute(
            "INSERT INTO email_deliveries VALUES(?,?,'old',?,NULL,?)",
            (mail.digest.digest_id, mail.address, state, "2026-10-22T00:00:00+00:00"),
        )
    assert mail.service.send(mail.message)[0].status == state
    assert mail.legacy.deliver_all(mail.digest)[0].status == state
    mail.handler.assert_not_called()


def test_original_is_authoritative(mail):
    mail.service.send(mail.message)
    with mail.subscribers.store.connection() as conn:
        conn.execute("""UPDATE notification_deliveries SET status='failed',retryable=1,
            next_retry_at='2000-01-01T00:00:00+00:00'""")
    assert mail.service.send(mail.message)[0].status == "accepted"
    mail.handler.assert_called_once()


def test_unresolved_history_blocks_first_publication(mail):
    with mail.subscribers.store.connection() as conn:
        conn.execute(
            "INSERT INTO email_deliveries VALUES('lost',?,'k','accepted',NULL,?)",
            (mail.address, "2026-10-22T00:00:00+00:00"),
        )
    assert mail.service.send(mail.message)[0].error_code == "history_unresolved"
    mail.handler.assert_not_called()


def test_rebuild_cannot_republish(mail):
    mail.legacy.deliver_all(mail.digest)
    new = mail.generator.generate(DAY, rebuild=True)
    assert new.digest_id != mail.digest.digest_id
    assert mail.service.send(digest_message(new))[0].error_code == "rebuild_blocked"
    assert mail.legacy.deliver_all(new)[0].error == "rebuild_blocked"
    assert mail.service.send(mail.message)[0].error_code == "digest_mismatch"
    mail.handler.assert_called_once()


def test_opt_out_after_claim(mail, monkeypatch):
    link = mail.subscribers.unsubscribe_link

    def opt_out(address, base):
        mail.subscribers.deactivate(address)
        return link(address, base)

    monkeypatch.setattr(mail.subscribers, "unsubscribe_link", opt_out)
    result = mail.service.send(mail.message)[0]
    assert (result.status, result.error_code) == ("skipped", "inactive")
    with mail.subscribers.store.connection() as conn:
        row = conn.execute(
            "SELECT status,retryable,error_code FROM notification_deliveries"
        ).fetchone()
        assert tuple(row) == ("failed", 0, "inactive")
    mail.handler.assert_not_called()


def test_crash_and_late_finish(mail):
    store = mail.subscribers.store
    first = store.claim(mail.digest.digest_id, mail.address)
    assert first and mail.service.send(mail.message)[0].status == "sending"
    reopened = EmailStore(mail.path, mail.policy)
    assert not reopened.claim(mail.digest.digest_id, mail.address)
    assert reopened.finish(first, "failed", None, retryable=True)
    second = reopened.claim(mail.digest.digest_id, mail.address)
    assert second and second != first
    assert not store.finish(first, "accepted", "late")
    assert reopened.finish(second, "unknown", None)
    assert not reopened.finish(second, "accepted", "late")
    assert mail.service.send(mail.message)[0].status == "unknown"
    mail.handler.assert_not_called()


def test_mixed_targets_no_duplicate(mail):
    mail.subscribers.subscribe("second@example.org")
    mail.handler.side_effect = [
        httpx.Response(201, json={"messageId": "first"}),
        httpx.Response(429),
        httpx.Response(201, json={"messageId": "second"}),
    ]
    assert [r.status for r in mail.service.send(mail.message)] == ["accepted", "failed"]
    assert [r.status for r in mail.legacy.deliver_all(mail.digest)] == ["accepted", "accepted"]
    assert all(r.reused for r in mail.service.send(mail.message))
    assert mail.handler.call_count == 3
