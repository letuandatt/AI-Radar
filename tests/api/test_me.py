from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from app.services.digest.formatter import digest_message
from app.services.email.subscriber_service import SubscriberService
from app.services.identity.consent import Publication
from app.services.identity.reviews import approve, snapshot
from app.services.intelligence.models import ContentBlock
from app.services.notification.channels import EmailNotificationChannel
from app.services.notification.config import NotificationConfig
from app.storage.knowledge.email_store import EmailStore
from app.storage.knowledge.notification_store import NotificationStatusStore
from tests.api.test_route_permissions import account_app, browser
from tests.api.test_web_sessions import LOGIN, state
from tests.services.digest.test_generator import DAY
from tests.services.digest.test_generator import digest_env as digest_env
from tests.services.intelligence.conftest import environment as environment
from tests.services.intelligence.test_refiner import prepared as prepared
from tests.services.intelligence.test_refiner import rebuild

PROFILE = "/api/v1/me/profile"
MAIL = "/api/v1/me/notifications"
PW = "/api/v1/me/password"
EMAIL = "alice@example.org"


def test_owner_and_password(tmp_path):
    app = account_app(None, tmp_path / "db")
    a, b, second = [browser(app, n) for n in ["alice", "bob", "alice"]]
    for route in (PROFILE, MAIL):
        assert browser(app).get(route).status_code == 401
    for key in ["email", "role", "account_id"]:
        assert a.put(PROFILE, json={"display_name": "new", key: "bob"}).status_code == 422
        assert a.put(MAIL, json={"email_digest": True, key: "bob"}).status_code == 422
    assert a.put(PROFILE, json={"display_name": "  Alice  "}).json()["display_name"] == "Alice"
    assert a.get(PROFILE).json()["email"] == EMAIL
    assert b.get(PROFILE).json()["display_name"] == "bob"
    data = dict(current_password="incorrect password", new_password="my new test passphrase")
    assert a.put(PW, json=data).status_code == 400
    data["current_password"] = LOGIN["password"]
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(lambda api: api.put(PW, json=data).status_code, [a, second])) == [
            204,
            401,
        ]
    assert not state(a)["viewer"] and not state(second)["viewer"]
    assert state(b)["viewer"]


@pytest.mark.parametrize("reason", ["hard_bounce", "spam", "unsubscribed", "blocked", "invalid"])
def test_no_reactivation(tmp_path, reason):
    app = account_app(None, tmp_path / "db")
    a = browser(app, "alice")
    store = EmailStore(tmp_path / "db")
    assert store.get(EMAIL) is None
    store.subscribe(EMAIL)
    assert a.get(MAIL).json()["effective_status"] == "confirmation_required"
    store.event(EMAIL, "receipt", reason, 3)
    store.event(EMAIL, "receipt", reason, 3)
    assert not a.get(MAIL).json()["can_change"]
    assert a.put(MAIL, json={"email_digest": True}).status_code == 409
    assert not store.get(EMAIL)["active"]


def test_review_and_consent_at_claim(digest_env, tmp_path):
    digest = digest_env[3].generate(DAY)
    path = tmp_path / "knowledge.db"
    app = account_app(None, path, public_sources=[dict(source_type="rss", source_name="a")])
    a = browser(app, "alice")
    config = NotificationConfig(enabled_channels=["email"])
    history = NotificationStatusStore(path, config)
    store = EmailStore(path, config)
    store.subscribe(EMAIL)
    policy = Publication(app.state.publication.scope, "https://site.example.org", True)
    policy.install(app.state.identity)
    store.review = policy.reviewed_message
    brevo = Mock()
    brevo.send_digest.return_value = "ok"
    channel = EmailNotificationChannel(SubscriberService(store), brevo, policy.origin)

    def send():
        return channel.deliver(digest_message(digest), EMAIL)

    assert send().error_code == "no_consent"
    assert a.put(MAIL, json={"email_digest": True}).json()["effective_status"] == "setup_incomplete"
    assert send().error_code == "not_public"
    digest.intelligence.sections[1].blocks = [
        ContentBlock(kind="notice", text="No trends", block_id="notice")
    ]
    digest.intelligence = rebuild(digest.intelligence)
    with app.state.identity.connection(write=True) as db:
        owner = db.execute("SELECT owner_id FROM identity_state").fetchone()[0]
        db.execute("UPDATE daily_digests SET payload_json=?", (digest.model_dump_json(),))
        preview = snapshot(db, DAY, policy.scope)
    approve(app.state.identity, DAY, policy.scope, owner, preview.fingerprint)
    history.set_paused("email", True)
    assert a.get(MAIL).json()["effective_status"] == "paused_by_admin"
    assert send().error_code == "paused"
    history.set_paused("email", False)
    a.put(MAIL, json={"email_digest": False})
    assert send().error_code == "no_consent"
    a.put(MAIL, json={"email_digest": True})
    assert (
        channel.deliver(
            digest_message(digest).model_copy(update={"html": "private"}), EMAIL
        ).error_code
        == "not_public"
    )
    brevo.send_digest.assert_not_called()
    assert send().status == "accepted"
    send()
    brevo.send_digest.assert_called_once()
