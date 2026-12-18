import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import Mock

import httpx
import pytest

from app.integrations.zalo.formatter import ZaloAnswerFormatter
from app.services.qa.models import ChatCitation, ChatResponse
from tests.fakes.zalo import signed, webhook


def test_concurrent_replay_and_restart(tmp_path):
    path = tmp_path / "db"
    handler, post = webhook(path, zalo_user_per_minute=1)
    handler.start()
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: handler.handle(*signed()), range(12)))
        assert all(r.ok for r in results) and sum(r.duplicate for r in results) == 11
        assert handler.handle(*signed("other")).http_status == 429
        handler.queue.join()
        handler.chat.ask.assert_called_once_with("Xin chào 🌷")
        post.assert_called_once()
        payload = json.loads(post.call_args.args[0].content)
        assert payload["recipient"] == {"user_id": "03"}
        assert "bằng chứng" in payload["message"]["text"]
        with handler.events.connection() as conn:
            row = conn.execute("SELECT * FROM zalo_events").fetchone()
            assert row["qa_status"] == "insufficient_context" and row["status"] == "completed"
        assert handler.deliveries.get(row["delivery_id"]).kind == "system"
    finally:
        handler.close()
    new, new_post = webhook(path)
    new.start()
    try:
        assert new.handle(*signed()).duplicate
        new.chat.ask.assert_not_called()
        new_post.assert_not_called()
    finally:
        new.close()


def test_cannot_steal_worker(tmp_path):
    first, _ = webhook(tmp_path / "db")
    second, post = webhook(tmp_path / "db")
    first.start()
    try:
        second.start()
        assert second.handle(*signed()).http_status == 503
        assert first.handle(*signed()).ok
        first.queue.join()
        post.assert_not_called()
    finally:
        second.close()
        first.close()


@pytest.mark.parametrize(
    "settings",
    [
        {"llm_fallback_providers": ["groq"], "groq_api_key": "demo"},
        {"embedding_provider": "cohere"},
        {"ollama_base_url": "https://remote.example.org"},
    ],
)
def test_no_egress_including_fallback(tmp_path, settings):
    handler, post = webhook(tmp_path / "db", **settings)
    handler.start()
    try:
        assert handler.handle(*signed()).http_status == 403
        handler.chat.ask.assert_not_called()
        post.assert_not_called()
        assert not handler.deliveries.list()
    finally:
        handler.close()


def test_queue_limit_and_ack_before_qa(tmp_path):
    busy, release = Event(), Event()
    handler, post = webhook(tmp_path / "db", zalo_queue_size=1)
    answer = handler.chat.ask.return_value

    def block(query):
        busy.set()
        release.wait(timeout=5)
        return answer

    handler.chat.ask.side_effect = block
    handler.start()
    try:
        assert handler.handle(*signed()).ok
        assert busy.wait(timeout=2)
        assert handler.handle(*signed("two")).ok
        assert handler.handle(*signed("three")).http_status == 503
        assert handler.handle(*signed("two")).duplicate
        post.assert_not_called()
        release.set()
        handler.queue.join()
        assert handler.handle(*signed("three")).ok
        handler.queue.join()
        assert post.call_count == 3
    finally:
        release.set()
        handler.close()


@pytest.mark.parametrize("qa_failed", [True, False])
def test_unknown_delivery_never_triggers_second_message(tmp_path, qa_failed):
    post = Mock(side_effect=httpx.ReadTimeout("private"))
    handler, _ = webhook(tmp_path / "db", post=post)
    if qa_failed:
        handler.chat.ask.side_effect = RuntimeError("private")
    handler.start()
    try:
        assert handler.handle(*signed()).ok
        handler.queue.join()
        assert handler.handle(*signed()).duplicate
        post.assert_called_once()
        assert handler.deliveries.list()[0].status == "unknown"
        with handler.events.connection() as conn:
            row = conn.execute("SELECT * FROM zalo_events").fetchone()
            assert row["status"] == "interrupted"
            assert row["qa_status"] == ("failed" if qa_failed else "insufficient_context")
    finally:
        handler.close()


def test_formatter_preserves_only_bounded_evidence():
    urls = [f"https://example.org/{i}" for i in range(4)] + ["http://127.0.0.1"]
    citations = [
        ChatCitation(knowledge_id="k", title="Title", url=url, relevance_score=1) for url in urls
    ]
    answer = ChatResponse(
        conversation_id="123",
        answer="<b>Hello</b> **news** https://bad.org \x00" + "x" * 2100,
        grounded=True,
        confidence=1,
        citations=citations,
    )
    text = ZaloAnswerFormatter().format(answer)
    assert len(text) <= 1900 and text.count("https://") == 3
    assert text.startswith("Hello news")
    assert all(value not in text for value in ("bad.org", "**", "<b>", "\x00", "127.0.0.1"))
