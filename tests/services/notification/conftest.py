from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from app.integrations.email.brevo_client import BrevoEmailClient
from app.services.digest.delivery import DigestDeliveryService
from app.services.digest.formatter import digest_message
from app.services.email.subscriber_service import SubscriberService
from app.services.notification.channels import EmailNotificationChannel
from app.services.notification.config import NotificationConfig
from app.services.notification.service import NotificationService
from app.storage.knowledge.email_store import EmailStore
from tests.services.digest.test_generator import digest_env as digest_env
from tests.services.intelligence.conftest import DAY
from tests.services.intelligence.conftest import environment as environment
from tests.services.intelligence.test_refiner import prepared as prepared


@pytest.fixture
def mail(tmp_path, digest_env):
    path = tmp_path / "knowledge.db"
    generator = digest_env[3]
    digest = generator.generate(DAY)
    policy = NotificationConfig(enabled_channels=["email"], retry_backoff_seconds=0)
    subscribers = SubscriberService(EmailStore(path, policy))
    address = "reader@example.org"
    person = subscribers.subscribe(address)
    handler = Mock(side_effect=lambda request: httpx.Response(201, json={"messageId": "receipt"}))
    client = BrevoEmailClient(
        "private",
        sender_email="sender@example.org",
        transport=httpx.MockTransport(handler),
        pause=Mock(side_effect=AssertionError),
    )
    base = "https://news.example.org"
    channel = EmailNotificationChannel(subscribers, client, base)
    legacy = DigestDeliveryService(subscribers, client, base)
    other_store = Mock()
    service = NotificationService({"email": channel}, policy, other_store, subscribers)
    return SimpleNamespace(
        path=path,
        generator=generator,
        digest=digest,
        policy=policy,
        subscribers=subscribers,
        address=address,
        person=person,
        handler=handler,
        client=client,
        base=base,
        channel=channel,
        legacy=legacy,
        other_store=other_store,
        service=service,
        message=digest_message(digest),
    )
