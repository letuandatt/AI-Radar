"""Deliver an already saved digest; never ingest, score or regenerate content."""

from app.core.logger import get_logger
from app.integrations.email.brevo_client import BrevoEmailClient
from app.pipelines.daily_digest import NotificationChannel
from app.services.digest.formatter import ZaloFormatter, digest_message
from app.services.digest.models import DailyDigest
from app.services.email.models import DeliveryOutcome, Subscriber, normalize_email
from app.services.email.subscriber_service import SubscriberService
from app.services.notification.channels import EmailNotificationChannel

logger = get_logger(__name__)


class DigestDeliveryService:
    """Sync API; async consumers must offload delivery with asyncio.to_thread."""

    def __init__(
        self,
        subscribers: SubscriberService,
        client: BrevoEmailClient,
        public_base_url: str,
        channel: NotificationChannel | None = None,
    ) -> None:
        self.subscribers = subscribers
        self.client = client
        self.base_url = public_base_url
        self.channel = channel

    def deliver_to_zalo(self, digest: DailyDigest) -> DeliveryOutcome:
        """Use the existing channel protocol; no live Zalo adapter is assumed."""
        if self.channel is None:
            return DeliveryOutcome(recipient="zalo", status="not_configured")
        try:
            sent = self.channel.send(ZaloFormatter().format(digest))
            return DeliveryOutcome(
                recipient=self.channel.name, status="accepted" if sent else "failed"
            )
        except Exception:
            return DeliveryOutcome(
                recipient=self.channel.name, status="failed", error="Channel failed"
            )

    def deliver_to_email(
        self,
        digest: DailyDigest,
        subscribers: list[Subscriber],
    ) -> list[DeliveryOutcome]:
        """Skip accepted/in-flight/ambiguous submissions and recheck current opt-outs."""
        if not digest.total_items:
            return []
        channel = EmailNotificationChannel(self.subscribers, self.client, self.base_url)
        message = digest_message(digest)
        results = []
        for email in dict.fromkeys(normalize_email(str(s.email)) for s in subscribers):
            result = channel.deliver(message, email)
            results.append(
                DeliveryOutcome(
                    recipient=email,
                    status="inactive" if result.error_code == "inactive" else result.status,
                    error=result.error_code,
                    message_id=result.provider_message_id,
                )
            )
        return results

    def deliver_all(self, digest: DailyDigest) -> list[DeliveryOutcome]:
        """Deliver through configured channels; failures remain explicit per recipient."""
        results = self.deliver_to_email(digest, self.subscribers.list_active())
        if self.channel is not None:
            results.append(self.deliver_to_zalo(digest))
        return results
