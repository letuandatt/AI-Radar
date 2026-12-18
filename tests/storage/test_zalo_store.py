import pytest

from app.services.notification.models import ChannelResult
from app.storage.knowledge.notification_store import NotificationStatusStore
from app.storage.knowledge.zalo_store import ZaloEventStore
from tests.fakes.zalo import NOW, webhook


def test_restart_interruption_and_purge(tmp_path):
    path = tmp_path / "archive"
    path.touch()
    clock = [NOW / 1000]
    deliveries = NotificationStatusStore(path)
    events = ZaloEventStore(path, clock=lambda: clock[0])
    uid = "c" * 64
    for key in ("before", "after", "closed", "pending"):
        assert events.accept(key, uid, 8, 8) == "received"
        if key == "before":
            continue
        assert events.begin(key)
        claim = deliveries.claim("zalo:" + key, "zalo", uid, "system")
        result = ChannelResult(status="accepted", provider_message_id="receipt")
        assert deliveries.finish(claim.delivery_id, claim.attempt_key, result)
        assert not deliveries.finish(
            claim.delivery_id, claim.attempt_key, ChannelResult(status="failed")
        )
        if key == "closed":
            events.finish(key, "answered", claim.delivery_id)
        if key == "pending":
            events.finish(key, "failed", claim.delivery_id, "reconcile")
    events = ZaloEventStore(path, clock=lambda: clock[0])
    with pytest.raises(RuntimeError):
        events.recover()
    with events.owner:
        events.recover()
    with events.connection() as conn:
        rows = {r["event_id"]: r for r in conn.execute("SELECT * FROM zalo_events")}
        assert rows["before"]["status"] == rows["after"]["status"] == "interrupted"
        assert rows["before"]["delivery_id"] is None
        assert rows["after"]["delivery_id"] is not None
    assert events.purge() == 0
    clock[0] += 31 * 86400
    assert events.purge() == 1
    assert events.seen("closed")
    assert events.accept("closed", uid, 1, 1) == "duplicate"
    with events.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM zalo_events").fetchone()[0] == 3


def test_rate_window_across_connections(tmp_path):
    clock = [NOW / 1000]
    handler, _ = webhook(tmp_path / "db", clock=lambda: clock[0])
    events = handler.events
    assert events.accept("a", "u", 1, 2) == "received"
    assert events.accept("b", "u", 1, 2) == "limited"
    assert events.accept("b", "v", 1, 2) == "received"
    again = ZaloEventStore(events.path, clock=lambda: clock[0])
    assert again.accept("a", "u", 1, 2) == "duplicate"
    assert again.accept("c", "w", 1, 2) == "limited"
    clock[0] += 60
    assert again.accept("c", "w", 1, 2) == "received"
