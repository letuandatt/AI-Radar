import json
from unittest.mock import Mock

from app.core.run_metrics import RunMetrics
from app.services.notification.channels import LogNotificationChannel
from app.services.notification.config import NotificationConfig
from app.services.notification.digest import publish
from app.services.notification.models import Claim, NotificationMessage
from app.services.notification.service import NotificationService
from tests.services.intelligence.conftest import DAY


def test_active_only_and_personalized_footer(mail):
    mail.subscribers.subscribe("other@example.org")
    for restriction in ({}, {"log": ["log"]}, {"email": []}, {"email": ["attacker@example.org"]}):
        assert not mail.service.send(mail.message, recipients=restriction)
    allowed = {"email": [mail.address, mail.address.upper(), "invalid", "attacker@example.org"]}
    (result,) = mail.service.send(mail.message, recipients=allowed)
    assert result.status == "accepted"
    assert mail.service.send(mail.message, recipients=allowed)[0].reused
    mail.handler.assert_called_once()
    request = mail.handler.call_args.args[0]
    assert request.method == "POST"
    payload = json.loads(request.content)
    assert payload["to"] == [{"email": mail.address}]
    link = mail.subscribers.unsubscribe_link(mail.address, mail.base)
    assert link in payload["textContent"] and link in payload["htmlContent"]
    row = mail.subscribers.store.delivery(mail.digest.digest_id, mail.address)
    assert row["attempt_key"] == payload["headers"]["idempotencyKey"]
    assert not mail.other_store.mock_calls


def test_unsupported_kind_and_local_claim(mail):
    message = NotificationMessage(kind="alert", subject="x", markdown="private")
    assert mail.service.send(message)[0].error_code == "unsupported_kind"
    mail.handler.assert_not_called()
    store = Mock()
    store.claim.return_value = Claim(delivery_id="id", attempt_key="key", attempts=1)
    service = NotificationService({"log": LogNotificationChannel()}, NotificationConfig(), store)
    assert service.send(message)[0].delivery_id == "id"
    store.finish.assert_called_once()


def test_saved_snapshot_and_metrics(mail):
    for accepted in (1, 0):
        run = RunMetrics.start("digest")
        assert publish(mail.generator, lambda: mail.service, DAY, run) == 0
        assert run.metrics["accepted"] == accepted
        assert run.metrics["skipped"] == 1 - accepted
    mail.handler.assert_called_once()


def test_no_delivery_without_ready_items():
    generator, factory = Mock(), Mock()
    generator.get_digest.return_value = None
    generator.generate.side_effect = LookupError()
    assert publish(generator, factory, DAY, RunMetrics.start("digest")) == 1
    generator.generate.assert_called_once_with(DAY, rebuild=False)
    generator.get_digest.return_value = Mock(total_items=0)
    assert publish(generator, factory, DAY, RunMetrics.start("digest")) == 0
    factory.assert_not_called()
