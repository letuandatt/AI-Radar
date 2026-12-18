from dataclasses import replace
from unittest.mock import Mock

import httpx
import pytest

from app.integrations.zalo.formatter import format_markdown
from app.integrations.zalo.policy import ZaloGrant, ZaloPolicy
from app.services.notification.models import NotificationMessage
from app.services.repository.bootstrap import create_notification_service
from tests.fakes.zalo import configured


def build(path, handler, *, source=None, now=lambda: 100, channels=("zalo",), **kwargs):
    config = configured(
        sqlite_path=path,
        notification={
            "enabled_channels": list(channels),
            "retry_backoff_seconds": 0,
            "max_attempts": 2,
        },
        **kwargs,
    )
    return create_notification_service(
        config,
        zalo_policy=ZaloPolicy(source, clock=now),
        zalo_transport=httpx.MockTransport(handler),
    )


def grant(oa, uid, identity):
    return ZaloGrant(
        oa, uid, identity, identity.split(":")[0], "cs", 90, 1e7, True, True, False, True
    )


def alert():
    return NotificationMessage(
        kind="alert", notification_id="alert:news", markdown="Tin mới 🌻", subject="News"
    )


@pytest.mark.parametrize(
    "bad",
    [
        dict(eligible=False),
        dict(has_permission=False),
        dict(blocked=True),
        dict(free=False),
        dict(oa_id="3"),
        dict(uid="3"),
        dict(kind="digest"),
        dict(expires_at=100),
        dict(purpose="ads"),
        dict(last_interaction=101),
        dict(notification_id="other"),
    ],
)
def test_proof_must_match_current_message(mail, bad):
    def denied(*args):
        return replace(grant(*args), **bad)

    service = build(mail.path, mail.handler, source=denied)
    assert service.send(alert())[0].error_code == "policy_not_verified"
    assert not service.store.list()
    mail.handler.assert_not_called()


def test_disjoint_configuration_and_restrictions(mail):
    assert build(mail.path, mail.handler).send(alert())[0].error_code == "policy_not_verified"
    assert (
        build(mail.path, mail.handler, zalo_id_hash_key="").send(alert())[0].status
        == "not_configured"
    )
    service = build(mail.path, mail.handler, source=grant, zalo_owner_id="", zalo_webhook_secret="")
    assert not service.send(alert(), recipients={"zalo": ["03"]})
    assert not service.send(alert(), recipients={"email": ["04"]})
    assert not service.store.list()
    mail.handler.assert_not_called()


def test_recheck_immediately_before_submit(mail):
    source = Mock(side_effect=[grant("02", "04", "alert:news"), None])
    service = build(mail.path, mail.handler, source=source)
    assert service.send(alert())[0].status == "skipped"
    assert service.store.list()[0].status == "skipped"
    mail.handler.assert_not_called()


def test_text_budget():
    link = "[AI](https://example.org/a)"
    assert format_markdown(link) == link
    assert format_markdown("https://x.org/" + "x" * 2000) == ""
    assert len(format_markdown("Tin mới 🌷" * 350)) == 1900
    assert (
        format_markdown(link + "\nhttps://x.org/" + "x" * 2000 + "\n" + link) == link + "\n" + link
    )
    assert format_markdown("ngắn\n" + "a" * 2000, 6) == "ngắn"
