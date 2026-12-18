import json
import sqlite3
from queue import Full
from unittest.mock import Mock

import httpx
import pytest

from app.integrations.zalo.zalo_client import ZaloDeliveryValidator, ZaloSendError
from app.services.qa import ChatResponse
from tests.fakes.zalo import signed, webhook


@pytest.mark.parametrize("value", [None, "", " ", "control\n", True, 3, {}, []])
def test_receipt_cannot_be_coerced(value):
    with pytest.raises(ZaloSendError) as exc:
        ZaloDeliveryValidator.receipt({"message_id": value}, "03")
    assert exc.value.unknown


def test_db_and_enqueue_failure_do_not_ack(tmp_path, monkeypatch):
    handler, post = webhook(tmp_path / "db")
    handler.start()
    try:
        for instance, attr, exc in [
            (handler.events, "accept", sqlite3.OperationalError()),
            (handler.queue, "put_nowait", Full()),
        ]:
            with monkeypatch.context() as change:
                change.setattr(instance, attr, Mock(side_effect=exc))
                assert handler.handle(*signed()).http_status == 503
            assert not handler.events.seen(handler.credentials.reference("event", "one"))
        handler.chat.ask.assert_not_called()
        post.assert_not_called()
        assert handler.handle(*signed()).ok
        handler.queue.join()
        post.assert_called_once()
    finally:
        handler.close()


def test_apology_is_not_qa_success(tmp_path, caplog):
    handler, post = webhook(tmp_path / "db")
    handler.chat.ask.side_effect = RuntimeError("private-error")
    handler.start()
    try:
        assert handler.handle(*signed()).ok
        handler.queue.join()
        post.assert_called_once()
        assert "thử lại" in json.loads(post.call_args.args[0].content)["message"]["text"]
        with handler.events.connection() as conn:
            event = conn.execute("SELECT * FROM zalo_events").fetchone()
            assert event["qa_status"] == "failed" and event["status"] == "completed"
        assert handler.deliveries.list()[0].status == "accepted"
        assert "private-error" not in caplog.text
    finally:
        handler.close()


def test_post_without_saved_completion_never_repeats(tmp_path, monkeypatch):
    handler, post = webhook(tmp_path / "db")
    monkeypatch.setattr(handler.deliveries, "finish", Mock(side_effect=sqlite3.OperationalError()))
    handler.start()
    try:
        assert handler.handle(*signed()).ok
        handler.queue.join()
        assert handler.handle(*signed()).duplicate
        assert handler.deliveries.list()[0].status == "sending"
        post.assert_called_once()
    finally:
        handler.close()


def test_private_markers_absent_after_grounded_qa(tmp_path, caplog):
    caplog.set_level("DEBUG")
    uid = "00678912341234"
    post = Mock(
        side_effect=lambda r: httpx.Response(
            200, json={"error": 0, "data": {"message_id": "oa-response"}}
        )
    )
    handler, _ = webhook(tmp_path / "db", post=post, zalo_owner_id=uid)
    handler.chat.ask.return_value = ChatResponse(
        conversation_id="unique",
        answer="private-answer",
        grounded=True,
        confidence=1,
        citations=[dict(knowledge_id="k", title="t", url="https://example.org", relevance_score=1)],
    )
    handler.start()
    try:
        result = handler.handle(*signed("private-event", "private-question", sender={"id": uid}))
        assert result.ok
        handler.queue.join()
        post.assert_called_once()
        payload = json.loads(post.call_args.args[0].content)
        assert payload["recipient"]["user_id"] == uid
        assert "private-answer" in payload["message"]["text"]
        with handler.events.connection() as conn:
            assert conn.execute("SELECT qa_status FROM zalo_events").fetchone()[0] == "answered"
            public = "".join(conn.iterdump()) + caplog.text + repr(result)
            for marker in (
                uid,
                "private-event",
                "private-question",
                "private-answer",
                "fake-oa",
                "fake-token",
            ):
                assert marker not in public
    finally:
        handler.close()


def test_delayed_claim_rechecks_reply_window(tmp_path, monkeypatch):
    from tests.fakes.zalo import NOW

    now = [NOW / 1000]
    handler, post = webhook(tmp_path / "db", clock=lambda: now[0])
    claim = handler.deliveries.claim

    def slow_claim(*args):
        result = claim(*args)
        now[0] += 301
        return result

    monkeypatch.setattr(handler.deliveries, "claim", slow_claim)
    handler.start()
    try:
        assert handler.handle(*signed()).ok
        handler.queue.join()
        post.assert_not_called()
        assert handler.deliveries.list()[0].status == "skipped"
    finally:
        handler.close()
