"""Local delivery and the common synchronous channel interface."""

import sqlite3
from contextlib import suppress
from hashlib import sha256
from typing import Literal, Protocol

from app.core.logger import get_logger
from app.integrations.email.brevo_client import BrevoEmailClient, EmailSendError
from app.integrations.zalo.credentials import ZaloCredentials
from app.integrations.zalo.formatter import format_markdown
from app.integrations.zalo.policy import ZaloPolicy
from app.integrations.zalo.zalo_client import ZaloOAClient, ZaloSendError
from app.services.email.subscriber_service import SubscriberService

from .config import ChannelName
from .models import ChannelResult, DeliveryOutcome, NotificationMessage

logger = get_logger(__name__)


class NotificationChannel(Protocol):
    @property
    def name(self) -> ChannelName: ...
    def send(self, message: NotificationMessage, recipient: str) -> ChannelResult: ...


class LogNotificationChannel:
    name: Literal["log"] = "log"

    def send(self, message: NotificationMessage, recipient: str) -> ChannelResult:
        logger.info(
            "notification=%s kind=%s status=accepted characters=%d",
            sha256(message.notification_id.encode()).hexdigest()[:16],
            message.kind,
            len(message.markdown),
        )
        return ChannelResult(status="accepted")


class DigestChannelAdapter:
    """The legacy boolean contract is safe only for local logging."""

    name = "log"

    def send(self, markdown: str) -> bool:
        logger.info("Legacy digest status=accepted characters=%d", len(markdown))
        return True


class UnconfiguredChannel:
    def __init__(self, name: ChannelName) -> None:
        self.name = name

    def send(self, message: NotificationMessage, recipient: str) -> ChannelResult:
        return ChannelResult(status="not_configured", error_code="channel_unavailable")


def dispatch(
    channel: NotificationChannel, message: NotificationMessage, recipient: str
) -> ChannelResult:
    """Never infer acceptance from an empty acknowledgement or an adapter exception."""
    try:
        result = channel.send(message, recipient)
        if channel.name != "log" and result.status == "accepted" and not result.provider_message_id:
            return ChannelResult(status="unknown", error_code="missing_receipt")
        return result
    except Exception:
        return ChannelResult(status="unknown", error_code="channel_interrupted")


def outcome(
    message: NotificationMessage,
    channel: ChannelName,
    recipient: str,
    result: ChannelResult,
    delivery_id: str | None = None,
) -> DeliveryOutcome:
    return DeliveryOutcome(
        notification_id=message.notification_id,
        kind=message.kind,
        channel=channel,
        recipient=recipient,
        status=result.status,
        delivery_id=delivery_id,
        error_code=result.error_code,
        provider_message_id=result.provider_message_id,
    )


class EmailNotificationChannel:
    """The only bridge to Brevo for both old and new digest callers."""

    name: Literal["email"] = "email"

    def __init__(self, subscribers: SubscriberService, client: BrevoEmailClient, base_url: str):
        self.subscribers = subscribers
        self.client = client
        self.base_url = base_url

    def send(self, message: NotificationMessage, recipient: str) -> ChannelResult:
        result = self.deliver(message, recipient)
        if result.status == "sending":
            return ChannelResult(status="skipped", error_code="in_flight")
        return ChannelResult(
            status=result.status,
            provider_message_id=result.provider_message_id,
            error_code=result.error_code,
        )

    def deliver(self, message: NotificationMessage, recipient: str) -> DeliveryOutcome:
        if message.kind != "digest" or not message.digest_id or not message.digest_date:
            return outcome(
                message,
                self.name,
                recipient,
                ChannelResult(status="skipped", error_code="unsupported_kind"),
            )
        if not message.html or not message.plain:
            return outcome(
                message,
                self.name,
                recipient,
                ChannelResult(status="failed", error_code="missing_template"),
            )
        store = self.subscribers.store
        try:
            claim = store.claim(
                message.digest_id, recipient, digest_date=message.digest_date, message=message
            )
        except sqlite3.Error:
            return outcome(
                message,
                self.name,
                recipient,
                ChannelResult(status="failed", error_code="storage_busy"),
            )
        if isinstance(claim, DeliveryOutcome):
            return claim
        key = claim.attempt_key
        result = self._submit(message, recipient, key)
        try:
            saved = store.finish(
                key,
                result.status,
                result.provider_message_id,
                error_code=result.error_code,
                retryable=result.retryable,
                retry_after_seconds=result.retry_after_seconds,
            )
        except Exception:
            # One best-effort write for reconciliation, never another POST.
            with suppress(Exception):
                store.finish(key, "unknown", None, error_code="storage_uncertain")
            saved = False
        if not saved:
            logger.warning("Email result needs reconciliation")
            result = ChannelResult(status="unknown", error_code="storage_uncertain")
        elif result.error_code == "inactive":
            result = ChannelResult(status="skipped", error_code="inactive")
        return outcome(message, self.name, recipient, result, claim.delivery_id)

    def _submit(self, message: NotificationMessage, email: str, key: str) -> ChannelResult:
        try:
            link = self.subscribers.unsubscribe_link(email, self.base_url)
            current = self.subscribers.store.get(email)
            if not current or not current["active"]:
                return ChannelResult(status="failed", error_code="inactive")
        except sqlite3.Error:
            return ChannelResult(status="failed", error_code="storage_busy", retryable=True)
        except Exception:
            return ChannelResult(status="failed", error_code="invalid_callback")
        try:
            receipt = self.client.send_digest(
                email,
                message.subject,
                message.html or "",
                link,
                plain=message.plain or "",
                idempotency_key=key,
                single_attempt=True,
            )
            if not isinstance(receipt, str) or not receipt.strip():
                return ChannelResult(status="unknown", error_code="missing_receipt")
            return ChannelResult(status="accepted", provider_message_id=receipt)
        except EmailSendError as exc:
            return ChannelResult(
                status="unknown" if exc.unknown else "failed",
                error_code="unconfirmed"
                if exc.unknown
                else "temporary"
                if exc.retryable
                else "rejected",
                retryable=exc.retryable,
                retry_after_seconds=exc.retry_after,
            )
        except Exception:
            return ChannelResult(status="unknown", error_code="submission_interrupted")


def submit_zalo(client: ZaloOAClient, uid: str, text: str, key: str | None) -> ChannelResult:
    """Map one submission to S29 outcomes, shared by replies and proactive sends."""
    try:
        receipt = client.send_text(uid, text, idempotency_key=key)
        return ChannelResult(status="accepted", provider_message_id=receipt)
    except ZaloSendError as exc:
        return ChannelResult(
            status="unknown" if exc.unknown else "failed",
            error_code=exc.code,
            retryable=exc.retryable,
            retry_after_seconds=exc.retry_after_seconds,
        )
    except Exception:
        return ChannelResult(status="unknown", error_code="unconfirmed")


class ZaloNotificationChannel:
    name: Literal["zalo"] = "zalo"

    def __init__(self, credentials: ZaloCredentials, client: ZaloOAClient, policy: ZaloPolicy):
        self.credentials = credentials
        self.client = client
        self.policy = policy

    def check(self, message: NotificationMessage, recipient: str) -> ChannelResult | None:
        if not self.client.available:
            return ChannelResult(status="not_configured", error_code="authorization")
        if recipient != self.credentials.recipient_id:
            return ChannelResult(status="skipped", error_code="wrong_recipient")
        if not self.policy.allows(self.credentials, message, recipient):
            return ChannelResult(status="skipped", error_code="policy_not_verified")
        if not format_markdown(message.markdown):
            return ChannelResult(status="skipped", error_code="empty_message")
        return None

    def send(
        self, message: NotificationMessage, recipient: str, *, attempt_key: str | None = None
    ) -> ChannelResult:
        denied = self.check(message, recipient)
        if denied:
            return denied
        if not attempt_key:
            return ChannelResult(status="skipped", error_code="claim_required")
        return submit_zalo(self.client, recipient, format_markdown(message.markdown), attempt_key)
